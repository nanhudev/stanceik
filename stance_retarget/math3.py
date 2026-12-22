"""Small batched rotation library. Column vectors, glTF XYZW quaternions."""

from __future__ import annotations
import numpy as np

I = np.eye(3)
X, Y, Z = I


def length(v):
    return np.linalg.norm(v, axis=-1)


def unit(v, fallback=Y):
    size = length(v)[..., None]
    return np.where(size > 1e-10, v / np.maximum(size, 1e-10), fallback)


def dot(a, b):
    return np.sum(a * b, axis=-1)


def transpose(m):
    return np.swapaxes(m, -1, -2)


def mv(m, v):
    return (m @ np.asarray(v)[..., None])[..., 0]


def axis_rotation(axis, angle):
    """Rotation around X=0, Y=1 or Z=2."""
    angle = np.asarray(angle, float)
    a, b = (axis + 1) % 3, (axis + 2) % 3
    out = np.broadcast_to(I, (*angle.shape, 3, 3)).copy()
    out[..., a, a] = out[..., b, b] = np.cos(angle)
    out[..., b, a] = np.sin(angle)
    out[..., a, b] = -np.sin(angle)
    return out


def qmatrix(q):
    q = np.asarray(q, float)
    if q.shape[-1] != 4 or not np.isfinite(q).all() or np.any(length(q) < 1e-12):
        raise ValueError("Invalid XYZW rotation")
    x, y, z, w = np.moveaxis(q / length(q)[..., None], -1, 0)
    rows = (
        1 - 2 * (y * y + z * z),
        2 * (x * y - z * w),
        2 * (x * z + y * w),
        2 * (x * y + z * w),
        1 - 2 * (x * x + z * z),
        2 * (y * z - x * w),
        2 * (x * z - y * w),
        2 * (y * z + x * w),
        1 - 2 * (x * x + y * y),
    )
    return np.stack(rows, axis=-1).reshape(*q.shape[:-1], 3, 3)


def quats(rot):
    """Largest-diagonal quaternion extraction, including half turns."""
    m = np.asarray(rot, float).reshape(-1, 3, 3)
    diag = np.diagonal(m, axis1=1, axis2=2)
    trace = diag.sum(1)
    pick = np.argmax(np.column_stack([2 * diag - trace[:, None], trace]), axis=1)
    q = np.empty((len(m), 4))
    for j in range(4):
        use = pick == j
        a = m[use]
        if j == 3:
            q[use, 3] = 1 + trace[use]
            for k in range(3):
                q[use, k] = (
                    a[:, (k + 2) % 3, (k + 1) % 3] - a[:, (k + 1) % 3, (k + 2) % 3]
                )
        else:
            s, t = (j + 1) % 3, (j + 2) % 3
            q[use, j] = 1 + 2 * a[:, j, j] - trace[use]
            q[use, s] = a[:, j, s] + a[:, s, j]
            q[use, t] = a[:, j, t] + a[:, t, j]
            q[use, 3] = a[:, t, s] - a[:, s, t]
    q /= length(q)[:, None]
    q[1:] *= np.cumprod(np.where(dot(q[:-1], q[1:]) < 0, -1.0, 1.0))[:, None]
    return q


def slerp(a, b, t):
    a = a / length(a)[..., None]
    b = b / length(b)[..., None]
    b = np.where(dot(a, b)[..., None] < 0, -b, b)
    theta = np.arccos(np.clip(dot(a, b), -1, 1))
    t = np.asarray(t, float)
    w = np.where(theta > 1e-6, np.sin((1 - t) * theta), 1 - t)
    v = np.where(theta > 1e-6, np.sin(t * theta), t)
    q = a * w[..., None] + b * v[..., None]
    return q / length(q)[..., None]


def align(a, b):
    """Shortest arc, deterministic perpendicular axis on antipodal vectors."""
    a, b = np.broadcast_arrays(unit(np.asarray(a)), unit(np.asarray(b)))
    q = np.concatenate([np.cross(a, b), (1 + dot(a, b))[..., None]], axis=-1)
    axis = np.cross(a, I[np.argmin(np.abs(a), axis=-1)])
    instead = np.concatenate([axis, np.zeros_like(q[..., -1:])], axis=-1)
    return qmatrix(np.where((length(q) < 1e-8)[..., None], instead, q))


def smooth(t):
    t = np.clip(t, 0.0, 1.0)
    return t * t * (3 - 2 * t)


def runs(mask):
    edges = np.diff(np.r_[0, np.asarray(mask, dtype=np.int8), 0])
    return list(zip(np.flatnonzero(edges == 1), np.flatnonzero(edges == -1)))
