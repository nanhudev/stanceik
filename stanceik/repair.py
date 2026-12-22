"""Optional motion-only residual prior for short interior limb occlusions.

Observed joints, timestamps, and image positions are never rewritten.
The model receives no pixels, identity, file names or per-clip labels.
"""

from pathlib import Path
import numpy as np
from scipy.ndimage import gaussian_filter1d
from scipy.interpolate import interp1d
from .evidence import intervals

BODY = (11, 12, 13, 14, 15, 16, 23, 24, 25, 26, 27, 28, 31, 32)
RIG = (5, 8, 6, 9, 7, 10, 11, 16, 12, 17, 13, 18, 14, 19)
LIMBS = ((2, 4), (3, 5), (8, 10, 12), (9, 11, 13))
DILATIONS = (1, 2, 4, 8, 4, 2, 1)
WIDTH = 80


def canonical(p):
    """Yaw-normalized, hip-centred body coordinates with a smooth heading."""
    center = p[:, 6:8].mean(1, keepdims=True)
    direction = (p[:, 0] - p[:, 1]) + (p[:, 6] - p[:, 7])
    direction[:, 1] = 0.0
    left = gaussian_filter1d(direction, 1.5, axis=0, mode="nearest")
    size = np.linalg.norm(left, axis=1, keepdims=True)
    left = np.where(size > 1e-4, left / np.maximum(size, 1e-5), [1.0, 0.0, 0.0])
    up = np.broadcast_to([0.0, 1.0, 0.0], left.shape)
    axes = np.stack([left, up, np.cross(left, up)], axis=-1)
    torso = p[:, 0:2].mean(1) - center[:, 0]
    scale = np.clip(np.median(np.linalg.norm(torso, axis=1)) / 0.52, 0.65, 1.45)
    return ((p - center) @ axes / scale).astype(np.float32), center, axes, scale


def _check(weights):
    shapes = {
        "stem": (56, WIDTH),
        "stem_b": (WIDTH,),
        "out": (WIDTH, 42),
        "out_b": (42,),
    }
    for i in range(len(DILATIONS)):
        shapes[f"w{i}"] = (3 * WIDTH, WIDTH)
        shapes[f"b{i}"] = (WIDTH,)
    if set(weights) != set(shapes):
        raise ValueError("prior_keys")
    if any(
        weights[k].shape != shape or not np.isfinite(weights[k]).all()
        for k, shape in shapes.items()
    ):
        raise ValueError("prior_values")
    return weights


def read_weights(path):
    from zipfile import ZipFile

    path = Path(path)
    if path.stat().st_size > 2_000_000:
        raise ValueError("prior_size")
    with ZipFile(path) as z:
        if sum(a.file_size for a in z.infolist()) > 2_000_000:
            raise ValueError("prior_size")
    with np.load(path, allow_pickle=False) as z:
        return _check({k: z[k].astype("f") for k in z.files})


def residual(x, weights):
    """The same temporal network used at training time, evaluated with NumPy."""
    w = weights

    def project(data, weight):
        # Some Accelerate builds set stray FP status bits for SGEMM. Check the actual output.
        with np.errstate(over="ignore", invalid="ignore", divide="ignore"):
            y = data @ weight
        if not np.isfinite(y).all():
            raise ValueError("nonfinite_temporal_output")
        return y

    h = project(x, w["stem"]) + w["stem_b"]
    for i, d in enumerate(DILATIONS):
        prev = np.pad(h, ((d, d), (0, 0)), mode="constant")
        window = np.concatenate((prev[: -2 * d], h, prev[2 * d :]), axis=1)
        y = project(window, w[f"w{i}"]) + w[f"b{i}"]
        h = h + y / (1 + np.exp(np.clip(-y, -40, 40)))
    return (project(h, w["out"]) + w["out_b"]).reshape(-1, 14, 3)


def repair(track, weights, *, threshold=0.18, max_seconds=0.85):
    """Return a new track plus provenance. Decline unsupported limb runs."""
    src = track["frames"]
    t = np.array([f.get("t", i / track["fps"]) for i, f in enumerate(src)], float)
    report = {"method": "temporal_residual_v1", "repaired": [], "joint_samples": 0}
    if len(t) < 10 or np.any(np.diff(t) <= 0):
        return track, report
    rows = np.zeros((len(t), 33, 4))
    for i, f in enumerate(src):
        if f.get("world") is not None and len(f["world"]):
            rows[i] = f["world"]
    rows[~np.isfinite(rows).all(axis=2)] = 0
    present = rows[:, BODY, 3] >= threshold
    if not ((present[:, [0, 1, 6, 7]].all(1)).mean() >= 0.88):
        return track, report
    fillable = np.zeros_like(present)
    # Only interpolate when both boundaries exist and the torso is trackable.
    for limb in LIMBS:
        for j in limb:
            for a, b in intervals(~present[:, j]):
                if (
                    a < 2
                    or b > len(t) - 2
                    or t[b] - t[a - 1] > max_seconds
                    or t[b] - t[a - 1] < 0.115
                ):
                    continue
                if not present[a:b][:, [0, 1, 6, 7]].all():
                    continue
                if not (present[a - 2 : a, j].all() and present[b : b + 2, j].all()):
                    continue
                fillable[a:b, j] = True
                report["repaired"].append({"landmark": BODY[j], "range": [a, b]})
    if not fillable.any():
        return track, report
    if not present.any(0).all():
        return track, dict(report, repaired=[])
    raw = rows[:, BODY, :3] * [1, -1, -1]
    for j in (0, 1, 6, 7):
        ok = present[:, j]
        raw[:, j] = interp1d(
            t[ok],
            raw[ok, j],
            axis=0,
            bounds_error=False,
            fill_value=(raw[ok, j][0], raw[ok, j][-1]),
        )(t)
    norm, center, axes, scale = canonical(raw)
    grid = np.linspace(t[0], t[-1], max(2, round((t[-1] - t[0]) * 30) + 1))
    if len(grid) > 5500:
        raise ValueError("duration")
    valid = interp1d(t, present.astype(float), axis=0, kind="nearest")(grid)
    smooth = norm.copy()
    for j in range(14):
        ok = present[:, j]
        for col in range(3):
            smooth[:, j, col] = np.interp(t, t[ok], norm[ok, j, col])
    features = interp1d(t, smooth, axis=0)(grid)
    inp = np.concatenate([features, valid[:, :, None]], axis=2).reshape(len(grid), -1)
    pred = interp1d(grid, residual(inp.astype("f"), weights), axis=0)(t)
    norm = smooth + np.clip(pred, -0.6, 0.6)
    solved = (norm * scale @ axes.transpose(0, 2, 1) + center) * [1, -1, -1]
    out = [dict(f) for f in src]
    for i in np.flatnonzero(fillable.any(1)):
        row = rows[i].copy()
        for j in np.flatnonzero(fillable[i]):
            idx = BODY[j]
            row[idx, :3] = solved[i, j]
            row[idx, 3] = 0.28
            report["joint_samples"] += 1
        out[i]["world"] = row.tolist()
    return dict(track, frames=out), report
