"""Detect brief bilateral label inversions without assuming forward travel."""

import numpy as np
from .solver import _unit

# MediaPipe's left/right face, upper limb and lower limb pairs.
_PAIRS = [(1, 4), (2, 5), (3, 6), *((i, i + 1) for i in range(7, 33, 2))]
_MIRROR = np.arange(33)
for _left, _right in _PAIRS:
    _MIRROR[_left], _MIRROR[_right] = _right, _left


def _classify(t, p, wc, im, ic):
    # A genuine turn can reverse the order in the image. On consecutive
    # updates it normally passes through a narrow or foreshortened pose.
    shoulder = _unit(p[:, 11] - p[:, 12], np.zeros(3))
    hip = _unit(p[:, 23] - p[:, 24], np.zeros(3))
    lateral = _unit(hip + shoulder, np.zeros(3))
    agree = (lateral[1:] * lateral[:-1]).sum(axis=1)
    chest = (im[:, 11] + im[:, 12] - im[:, 23] - im[:, 24]) * 0.5
    width = np.maximum(1.0, np.linalg.norm(chest, axis=1))
    dx = (im[:, 11, 0] - im[:, 12, 0] + im[:, 23, 0] - im[:, 24, 0]) / width
    side = np.clip(dx / 0.7, -1.0, 1.0)
    conf = np.minimum(wc, ic)[:, [11, 12, 23, 24]].min(axis=1)
    weight = np.minimum(conf[1:], conf[:-1])
    elapsed = np.diff(t)
    # Positive costs resist a change of assignment. A long gap contains
    # insufficient evidence to infer that a label swap took place.
    continuity = 0.48 * agree + 0.52 * side[1:] * side[:-1]
    switch = 0.38 + 1.8 * continuity * weight * (elapsed < 0.13)
    dt = np.clip(np.r_[elapsed, np.median(elapsed)], 1.0 / 240.0, 0.13)
    penalty = 2.1 * dt
    best = np.array([0.0, penalty[0]])
    back = np.empty((len(t), 2), dtype=bool)
    for j, cost in enumerate(switch, 1):
        other = best[::-1] + cost
        back[j] = other < best
        best = np.minimum(best, other)
        best[1] += penalty[j]
    swapped = np.empty(len(t), dtype=bool)
    swapped[-1] = best[1] < best[0]
    for j in range(len(t) - 1, 0, -1):
        swapped[j - 1] = swapped[j] ^ back[j, int(swapped[j])]
    return swapped


def reconcile(t, blocks, p, wc, im, ic):
    if blocks is None:
        start = end = np.arange(len(t))
    else:
        start, end = blocks
    swap = _classify(t[start], p[end], wc[end], im[end], ic[end])
    mask = np.repeat(swap, end - start + 1)
    if mask.any():
        for data in (p, wc, im, ic):
            data[mask] = data[mask][:, _MIRROR]
    return mask
