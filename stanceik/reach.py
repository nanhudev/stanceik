"""Joint pelvis and foot-anchor correction for fast, tracked locomotion.

Solve for a smooth, bounded pelvis displacement and one horizontal offset
per uninterrupted support. The contact schedule, planted duration, skeleton
lengths and net horizontal displacement are invariant. A soft reach penalty
keeps incompatible observations from forcing an unbounded crouch.
"""

from __future__ import annotations
import numpy as np
from scipy import sparse
from scipy.optimize import minimize


def fit(t, root, body, legs, targets, mask, scale, original, initial):
    from .solver import _SIDES, _extend, _accel

    n = len(t)
    if n < 3 or not mask.any():
        return root, targets
    ids = []
    events = []
    vectors = []
    limits = []
    sides = []
    start = 0
    for i, side in enumerate(_SIDES):
        observed = mask[:, 2 * i : 2 * i + 2]
        support = observed.any(1)
        frames = np.flatnonzero(support)
        same = (observed[1:] & observed[:-1]).any(1)
        index = np.cumsum(support & ~np.r_[False, same]) - 1 + start
        if len(frames):
            start = index[frames[-1]] + 1
        ids.append(frames)
        events.append(index[frames])
        sides.append((frames, index[frames]))
        h = root + body[side + "Hip"] - targets[i][0]
        vectors.append(h[frames] / scale)
        limits.extend([sum(legs[i].lengths) / scale - 0.003] * len(frames))
    frame = np.concatenate(ids)
    support = np.concatenate(events)
    reach = np.asarray(limits)
    h = np.concatenate(vectors)
    # Normalized metres. Use actual timestamps for the correction derivatives.
    D = sparse.diags((-1 / np.diff(t), 1 / np.diff(t)), (0, 1), shape=(n - 1, n))
    A = _accel(t)
    regularizer = ((D.T @ D) / 0.76**2 + (A.T @ A) / 6.0**2).tocsr()
    w = np.broadcast_to(1 / np.square([0.043, 0.067, 0.043]), (n, 3))
    wa = np.bincount(support)[:, None] / 0.063**2
    k = len(wa)
    size = n * 3

    def unpack(x):
        return x[:size].reshape(n, 3), x[size:].reshape(k, 2)

    def loss(x):
        dr, da = unpack(x)
        u = h + dr[frame]
        u[:, (0, 2)] -= da[support]
        r = np.linalg.norm(u, axis=1)
        err = np.maximum(0, r - reach)
        gr = regularizer @ dr + w * dr
        ga = wa * da
        energy = (dr * gr).sum() + (da * ga).sum() + np.dot(err, err) / 0.0035**2
        pulls = u * (err / (0.0035**2 * np.maximum(1e-6, r)))[:, None]
        np.add.at(gr, frame, pulls)
        np.add.at(ga, support, -pulls[:, (0, 2)])
        return 0.5 * energy, np.concatenate((gr.ravel(), ga.ravel()))

    # Both optimization stages spend the same displacement budget.
    offsets = np.zeros((k, 2))
    for i, (frames, index) in enumerate(sides):
        offsets[index] = (targets[i][0][frames] - initial[i][0][frames])[
            :, [0, 2]
        ] / scale
    used = np.r_[((root - original) / scale).ravel(), offsets.ravel()]
    low = np.r_[np.tile([-0.12, -0.15, -0.12], n), np.full(k * 2, -0.19)]
    high = np.r_[np.tile([0.12, 0.065, 0.12], n), np.full(k * 2, 0.19)]
    bounds = list(zip(low - used, high - used))
    for i in (0, 2, size - 3, size - 1):
        bounds[i] = (0.0, 0.0)
    result = minimize(
        loss,
        np.zeros(size + 2 * k),
        method="L-BFGS-B",
        jac=True,
        bounds=bounds,
        options={"maxiter": 110, "ftol": 1e-8, "gtol": 0.0001},
    )
    if not np.isfinite(result.x).all():
        return root, targets
    dr, da = unpack(result.x * scale)
    adjusted = []
    for (frames, index), (ankle, heel, toe) in zip(sides, targets):
        fix = np.zeros_like(root)
        fix[frames] = -dr[frames]
        fix[np.ix_(frames, [0, 2])] += da[index]
        planted = np.zeros(n, bool)
        planted[frames] = True
        pos = ankle + dr + _extend(fix, planted, t)
        pos[:, 1] = np.maximum(pos[:, 1], -np.minimum(heel[:, 1], toe[:, 1]))
        adjusted.append((pos, heel, toe))
    return root + dr, adjusted
