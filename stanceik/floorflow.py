"""Planar odometry from a short window of static floor texture.

Unproject image coordinates into camera-height units. A level surface moves
rigidly in this space if pitch, roll and zoom stay constant. Estimate yaw
and XZ translation jointly. Every fifth correspondence is diagnostic only.
"""

from __future__ import annotations
from dataclasses import dataclass
import numpy as np
from scipy.optimize import minimize


class UnsupportedCamera(ValueError):
    """The recording does not support a reliable ground-plane estimate."""


def exclude(gray, frame):
    import cv2

    h, w = gray.shape
    canvas = np.zeros((h, w), dtype=np.uint8)
    canvas[int(h * 0.40) : int(h * 0.975), int(w * 0.02) : int(w * 0.98)] = 255
    if not frame["image"]:
        return canvas
    pts = np.asarray(frame["image"])
    pts = pts[pts[:, 3] > 0.15]
    if len(pts) == 0:
        return canvas
    v = pts[:, :2] * [w, h]
    pad = max(h * 0.047, np.ptp(v[:, 1]) * 0.12)
    x, y = (np.min(v, axis=0) - pad).astype(int)
    X, Y = (np.max(v, axis=0) + pad).astype(int)
    cv2.rectangle(canvas, (x, y), (X, Y), 0, thickness=-1)
    return canvas


def pairs(gray, nxt, mask, mask2):
    import cv2

    h, w = gray.shape
    scale = w / 1080
    points = cv2.goodFeaturesToTrack(
        gray,
        maxCorners=215,
        qualityLevel=0.012,
        minDistance=max(5, 19 * scale),
        mask=mask,
        blockSize=5,
    )
    if points is None or len(points) < 8:
        return np.empty((0, 5), dtype="f")
    win = 2 * int(max(5, 11 * scale)) + 1
    lk = dict(
        winSize=(win, win),
        maxLevel=2,
        criteria=(cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 16, 0.018),
    )
    nextp, good, err = cv2.calcOpticalFlowPyrLK(gray, nxt, points, None, **lk)
    back, ok, _ = cv2.calcOpticalFlowPyrLK(nxt, gray, nextp, None, **lk)
    p, q, r = [z.reshape(-1, 2) for z in (points, nextp, back)]
    end = np.rint(q).astype(int)
    valid = (
        (good[:, 0] & ok[:, 0]).astype(bool)
        & (np.linalg.norm(p - r, axis=1) <= max(0.45, scale * 0.95))
        & (err[:, 0] < 17)
    )
    valid &= mask2[np.clip(end[:, 1], 0, h - 1), np.clip(end[:, 0], 0, w - 1)] > 0
    return np.column_stack((p[valid], q[valid], err[valid]))


class Tracker:
    """Streaming correspondences and optional bounded initial reacquisition."""

    def __init__(self, *, retry=False):
        from .opening import Opening

        self.opening = Opening() if retry else None
        self.prev = None
        self.mask = None
        self.segments = []
        self.repeats = []
        self.count = 0
        self.wh = None

    def push(self, rgb, frame):
        import cv2

        if self.opening is not None:
            self.opening.push(rgb, frame)
        same = False
        pts = np.empty((0, 5), dtype="f")
        if rgb is None:
            self.prev = self.mask = None
        else:
            gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
            self.wh = gray.shape[::-1]
            mask = exclude(gray, frame)
            if self.prev is not None and min(gray.shape) >= 48:
                from .cadence import repeated

                same = repeated(self.prev, gray)
                pts = pairs(self.prev, gray, self.mask, mask)
            self.prev = gray
            self.mask = mask
        if self.count:
            self.segments.append(pts)
            self.repeats.append(same)
        self.count += 1

    def observations(self):
        if self.wh is None or len(self.segments) < 9:
            raise UnsupportedCamera("short_recording")
        return dict(
            pairs=np.concatenate(self.segments),
            offsets=np.cumsum([0] + [len(x) for x in self.segments]),
            frame_wh=self.wh,
            repeated=np.array(self.repeats, dtype=bool),
        )


@dataclass
class Ground:
    horizon: float
    focal: float
    width: int
    height: int

    @property
    def tilt(self):
        return (self.height * 0.5 - self.horizon) / self.focal

    def plane(self, uv):
        t = self.tilt
        y = np.maximum(uv[..., 1] - self.horizon, 0.02 * self.height)
        return np.stack(
            [
                (uv[..., 0] - 0.5 * self.width) * np.sqrt(1 + t * t) / y,
                self.focal * (1 + t * t) / y - t,
            ],
            axis=-1,
        )

    def image(self, xz):
        t = self.tilt
        y = self.focal * (1 + t * t) / np.maximum(0.05, xz[..., 1] + t)
        return np.stack(
            [0.5 * self.width + xz[..., 0] * y / np.sqrt(1 + t * t), self.horizon + y],
            axis=-1,
        )


def rotate(x, a):
    c = np.cos(a)
    s = np.sin(a)
    return np.stack(
        [x[..., 0] * c - x[..., 1] * s, x[..., 0] * s + x[..., 1] * c], axis=-1
    )


def rigid(a, b, w):
    base = w / (w.sum(axis=1, keepdims=True) + 1e-10)
    p = np.einsum("ni,nij->nj", base, a)
    q = np.einsum("ni,nij->nj", base, b)
    x = a - p[:, None]
    y = b - q[:, None]
    cos = np.einsum("ni,nij,nij->n", base, x, y)
    sin = np.sum(base * (x[..., 0] * y[..., 1] - x[..., 1] * y[..., 0]), axis=1)
    theta = np.arctan2(sin, cos)
    return theta, q - rotate(p, theta)


def padded(arr):
    p = arr["pairs"]
    offsets = arr["offsets"]
    n = np.diff(offsets)
    out = np.zeros((len(n), max(1, n.max()), 5), dtype="f8")
    keep = np.zeros(out.shape[:2], bool)
    for i, (a, b) in enumerate(zip(offsets, offsets[1:])):
        out[i, : b - a] = p[a:b]
        keep[i, : b - a] = True
    # Reserve every fifth correspondence for diagnostics.
    kept = keep.copy()
    kept[:, ::5] = False
    return out, kept, (keep & ~kept)


def fit_batch(g, u, valid, *, iters=5):
    a = g.plane(u[:, :, :2])
    b = g.plane(u[:, :, 2:4])
    span = np.maximum(0.01, np.minimum(u[:, :, 1], u[:, :, 3]) - g.horizon) / g.height
    w0 = valid * span**3 / (1 + (u[:, :, 4] / 8) ** 2)
    w = w0
    for j in range(iters):
        angles, shift = rigid(a, b, w)
        px = g.image(rotate(a, angles[:, None]) + shift[:, None])
        error = np.linalg.norm(px - u[:, :, 2:4], axis=2)
        w = w0 / (1 + (error / (max(0.9, 7 * 0.45**j) * g.width / 1080)) ** 2)
    return angles, shift, error


def estimate(arr, track, *, focal_px=None):
    """Fit one horizon and focal length; retain out-of-fit reprojection diagnostics."""
    if not len(arr["pairs"]):
        raise UnsupportedCamera("insufficient_texture")
    pairs, train, test = padded(arr)
    w, h = map(int, arr["frame_wh"])
    if len(pairs) != len(track["frames"]) - 1:
        raise ValueError("camera_length")
    if focal_px is not None and (
        not np.isfinite(focal_px) or not 0.15 <= focal_px / track["width"] <= 6
    ):
        raise ValueError("invalid_focal_length")
    # Treat duplicate frames as recording cadence, not as unreliable rotations.
    norm = np.linalg.norm(pairs[:, :, 2:4] - pairs[:, :, :2], axis=2)
    median_flow = np.array(
        [float(np.median(a[sel])) if sel.any() else 0.0 for a, sel in zip(norm, train)]
    )
    moving = np.flatnonzero((median_flow > 1.5 * w / 1080) & (train.sum(1) > 18))
    if len(moving) < max(6, 0.085 * len(train)):
        raise UnsupportedCamera("insufficient_ground_motion")
    ids = moving[np.linspace(0, len(moving) - 1, min(len(moving), 65)).astype(int)]
    sample = pairs[ids, ::2]
    keep = train[ids, ::2]
    f0 = focal_px / track["width"] if focal_px is not None else None

    def model(x):
        return Ground(
            float(x[0] * h), float((f0 if f0 is not None else x[1]) * w), w, h
        )

    def score(x):
        _, _, e = fit_batch(model(x), sample, keep, iters=4)
        distance = np.minimum(e[keep] * 1080 / w, 12.0)
        return float(np.mean(np.log1p((distance / 1.5) ** 2)))

    starts = [(0.16, 0.57), (0.08, 0.80), (0.255, 0.85), (0.23, 1.20), (0.01, 1.2)]
    if f0 is not None:
        starts = [(a,) for a, _ in starts]
    bounds = [(-0.25, 0.335), (0.32, 1.8)][: len(starts[0])]
    initial = min(starts, key=score)
    opt = minimize(
        score,
        initial,
        bounds=bounds,
        method="Nelder-Mead",
        options={"xatol": 0.0006, "maxiter": 80},
    )
    # Translation alone identifies the horizon, but a continuum of focal
    # lengths explains the same projective flow. If the focal profile is flat
    # or the numerical fit hits a bound, disclose our neutral FOV prior and
    # repeat the horizon fit under that constraint.
    assumed = False
    if f0 is None:
        focal = opt.x[1]
        profile = [
            score((opt.x[0], factor * focal)) - opt.fun for factor in (0.85, 1.15)
        ]
        if min(profile) < 0.001 or focal <= 0.324 or focal >= 1.796:
            f0 = max(0.5, h / w)
            assumed = True
            bounds = bounds[:1]
            opt = minimize(
                score,
                [opt.x[0]],
                method="Nelder-Mead",
                bounds=bounds,
                options={"xatol": 0.0002, "maxiter": 60},
            )
    g = model(opt.x)
    if any(
        abs(x - lo) < 0.004 or abs(x - hi) < 0.004 for x, (lo, hi) in zip(opt.x, bounds)
    ):
        raise UnsupportedCamera("uncertain_floor_calibration")
    # Work in blocks for long clips to bound transient allocations.
    batches = [
        fit_batch(g, pairs[a : a + 240], train[a : a + 240])
        for a in range(0, len(train), 240)
    ]
    angles, shift, error = [np.concatenate(rows) for rows in zip(*batches)]
    err = error * 1080 / w
    fraction = np.sum(train & (err < 2.0), axis=1) / np.maximum(1, train.sum(axis=1))
    residuals = err[moving][test[moving]]
    measured = (fraction > 0.42) & (np.abs(angles) < 0.38)
    if (
        len(residuals) < 16
        or np.median(residuals) > 2.5
        or measured[moving].mean() < 0.65
        or (train.sum(1) > 10).mean() < 0.75
    ):
        raise UnsupportedCamera("inconsistent_ground_motion")
    sx = track["width"] / w
    sy = track["height"] / h
    summary = dict(
        validation_correspondences=int(residuals.size),
        validation_median_px=float(np.median(residuals) * track["width"] / 1080),
        validation_p90_px=float(np.quantile(residuals, 0.9) * track["width"] / 1080),
        moving_pairs=int(len(moving)),
        supported_moving_pairs=int(measured[moving].sum()),
        focal_supplied=focal_px is not None,
        focal_assumed=assumed,
    )
    return dict(
        format="stanceik/ground/1",
        **(
            {"repeat_mask": np.asarray(arr["repeated"], bool).tolist()}
            if "repeated" in arr
            else {}
        ),
        horizon_px=float(g.horizon * sy),
        focal_px=float(g.focal * sx),
        angle_rad=angles.tolist(),
        translation_xz=shift.tolist(),
        inliers=fraction.tolist(),
        background_motion_px=(median_flow * sx).tolist(),
        diagnostics=summary,
    )
