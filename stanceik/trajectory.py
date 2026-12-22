"""Sparse lower-body trajectory adjustment with exact shared support parameters."""

from __future__ import annotations
import numpy as np
from scipy import sparse
from scipy.sparse.linalg import spsolve
from .solver import _accel, _SIDES


def map_rows(mask):
    n = len(mask)
    order = np.arange(n * 15).reshape(n, 5, 3)
    order[[0, -1], 0, 0] = -1
    order[[0, -1], 0, 2] = -1
    for i in range(2):
        block = mask[:, 2 * i : 2 * i + 2]
        planted = block.any(1)
        same = (block[1:] & block[:-1]).any(1)
        starts = np.maximum.accumulate(
            np.where(planted & ~np.r_[False, same], np.arange(n), 0)
        )
        order[planted, 3 + i] = order[starts[planted], 3 + i]
        order[planted, 3 + i, 1] = -1
    selected = np.flatnonzero(order.ravel() >= 0)
    keys, inverse = np.unique(order.ravel()[selected], return_inverse=True)
    # Eliminate local coordinates first. A long shared support would otherwise
    # fill the entire temporal band during sparse factorization.
    permutation = np.argsort(np.bincount(inverse) > 12, kind="stable")
    keys = keys[permutation]
    inverse = np.argsort(permutation)[inverse]
    return sparse.csr_matrix(
        (np.ones(len(selected)), (selected, inverse)), shape=(15 * n, len(keys))
    ), keys


def fit(t, root, body, legs, targets, mask, scale, raw):
    n = len(t)
    T, idx = map_rows(mask)
    base = np.empty((n, 5, 3))
    base[:, 0] = root
    for i in range(2):
        base[:, 1 + i] = root + raw[:, 25 + i]
        base[:, 3 + i] = targets[i][0]
    base = base / scale
    # Normalize by leg scale. Time lives in seconds, not frame numbers.
    # Each sigma is a motion prior, not a calibrated error bar.
    # Framewise observation + acceleration + jerk.
    dur = np.clip(np.diff(t), 0.008, 0.10)
    A = _accel(np.r_[0, np.cumsum(dur)])
    V = sparse.diags((-1 / dur[1:-1], 1 / dur[1:-1]), (0, 1), shape=(n - 3, n - 2))
    J = V @ A
    sigma = np.r_[0.036, 0.054, 0.036, [0.060] * 6, [0.060] * 6]
    sa = np.repeat([5.0, 14.0, 14.0, 29.0, 29.0], 3)
    sj = np.repeat([290.0, 540.0, 540.0, 950.0, 950.0], 3)
    accel = sparse.kron(A.T @ A, sparse.diags(sa**-2), format="csr")
    smooth = accel + sparse.kron(J.T @ J, sparse.diags(sj**-2), format="csr")
    H = T.T @ (smooth + sparse.diags(np.tile(sigma**-2, n))) @ T
    g = T.T @ (smooth @ base.ravel())
    low = (
        np.broadcast_to(
            np.r_[-0.105, -0.13, -0.105, [-0.6] * 6, [-0.17] * 6],
            base.reshape(n, 15).shape,
        )
        .copy()
        .reshape(base.shape)
    )
    hi = (
        np.broadcast_to(
            np.r_[0.105, 0.06, 0.105, [0.6] * 6, [0.17] * 6], base.reshape(n, 15).shape
        )
        .copy()
        .reshape(base.shape)
    )
    for i, (_, heel, toe) in enumerate(targets):
        low[:, 3 + i, 1] = np.maximum(
            -0.15, -np.minimum(heel[:, 1], toe[:, 1]) / scale - base[:, 3 + i, 1]
        )
    lo = low.ravel()[idx]
    hi = hi.ravel()[idx]
    # Sparse linear map from one editable displacement per variable to each bone vector.
    mat = np.array(
        [[-1, 1, 0, 0, 0], [-1, 0, 1, 0, 0], [0, -1, 0, 1, 0], [0, 0, -1, 0, 1]]
    )
    K = sparse.kron(
        sparse.eye(n), sparse.kron(sparse.csr_matrix(mat), np.eye(3)), format="csr"
    )
    D = K @ T
    h = (K @ base.ravel()).reshape(n, 4, 3)
    h[:, :2] -= np.stack([body[side + "Hip"] for side in _SIDES], axis=1) / scale
    h = h.reshape(-1, 3)
    lengths = np.tile(np.array([l.lengths for l in legs]).T.ravel() / scale, n)
    x = np.zeros(len(idx))
    groups = np.repeat(np.arange(len(h)), 3)
    # Damped Gauss-Newton: gradually tighten the length constraints.
    # The final analytic IK step restores exact segment lengths.
    for it, sd in enumerate(
        [0.025, 0.012, 0.006, 0.004, 0.003, 0.002, 0.0015, 0.001, 0.001, 0.001, 0.001]
    ):
        u = h + (D @ x).reshape(-1, 3)
        r = np.linalg.norm(u, axis=1)
        axes = u / np.maximum(r[:, None], 1e-7)
        P = (
            sparse.csr_matrix(
                (axes.ravel(), (groups, np.arange(len(groups)))),
                shape=(len(h), len(groups)),
            )
            @ D
        )
        outside = x - np.clip(x, lo, hi)
        penalty = 1 / 0.0025**2
        b = H @ x + g + P.T @ ((r - lengths) / sd**2) + outside * penalty
        L = H + (P.T @ P) / sd**2 + sparse.diags(70 + (outside != 0) * penalty)
        step = spsolve(L.tocsc(), b, permc_spec="NATURAL")
        x -= step * (0.84 if it > 1 else 1.0)
    points = (base + (T @ np.clip(x, lo, hi)).reshape(n, 5, 3)) * scale
    fit_root = points[:, 0]
    new_targets = []
    pole = raw.copy()
    for i, (_, heel, toe) in enumerate(targets):
        pole[:, 25 + i] = points[:, 1 + i] - fit_root
        new_targets.append((points[:, 3 + i], heel, toe))
    from .reach import fit as finish

    root2, t2 = finish(t, fit_root, body, legs, new_targets, mask, scale, root, targets)
    for i in range(2):
        pole[:, 25 + i] += 0.5 * (t2[i][0] - new_targets[i][0] - root2 + fit_root)
    return root2, t2, pole
