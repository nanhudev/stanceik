"""Synchronize a causal detector and background poses on repeated display frames."""

from __future__ import annotations
import numpy as np


def repeated(previous, current):
    # A stationary camera is not a duplicate. Check foreground as well as floor
    # and ignore small compression deltas. Four interleaved rows cover thin objects.
    import cv2

    a = cv2.absdiff(previous[::2, ::2], current[::2, ::2])
    return bool(
        np.mean(a >= 10) < 0.0007 and a.mean() < 0.24 and np.mean(a >= 32) < 0.00006
    )


def groups(stamp, flags):
    """Only short repeated runs in a sustained low-update-rate capture qualify."""
    n = len(stamp)
    if len(flags) != n - 1:
        raise ValueError("repeat_mask_size")
    if n < 12 or np.sum(flags) < 0.12 * (n - 1):
        return None
    edges = np.r_[0, np.flatnonzero(~flags) + 1, n]
    stride = np.diff(edges)
    if len(stride) < 6 or np.median(stride) > 5:
        return None
    t = np.asarray(stamp)
    dur = t[edges[1:] - 1] - t[edges[:-1]]
    eligible = (dur < 0.15) & (stride <= 6) & (stride > 1)
    if np.sum(eligible) < 3:
        return None
    active = np.ones(n, bool)
    for a, b in zip(edges[:-1][eligible], edges[1:][eligible]):
        active[a + 1 : b] = False
    start = np.flatnonzero(active)
    end = np.r_[start[1:] - 1, n - 1]
    return start, end


def linear(values, t, start):
    """Interpolate yaw after unwrapping, and position in the same world frame."""
    k = np.searchsorted(start, np.arange(len(t)), side="right") - 1
    ia = start[k]
    ib = start[np.minimum(k + 1, len(start) - 1)]
    alpha = ((t - t[ia]) / np.maximum(1e-10, t[ib] - t[ia])).reshape(
        (-1,) + (1,) * (values.ndim - 1)
    )
    return (1 - alpha) * values[ia] + alpha * values[ib]


def settle(stamp, blocks, points, confidence):
    # Native causal filters continue settling during a held picture. Align the
    # last estimate on that picture with the instant at which it first appeared.
    # Keep missing observations missing, including at either edge of a dropout.
    start, end = blocks
    data = points.copy()
    weight = confidence.copy()
    valid = (confidence[end] > 0.035) & (confidence[start] > 0.035)
    data[start] = np.where(valid[:, :, None], points[end], points[start])
    weight[start] = np.where(valid, confidence[end], confidence[start])
    ok = linear((weight > 0.035).astype(float), stamp, start) > 0.9999
    use = ok & (confidence > 0.035)
    points[use] = linear(data, stamp, start)[use]
    confidence[use] = linear(weight, stamp, start)[use]
