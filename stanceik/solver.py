"""Static-camera MediaPipe landmarks to a metric, right-handed Y-up joint track."""

from typing import NamedTuple

import numpy as np
from scipy import sparse
from scipy.linalg import solveh_banded
from scipy.ndimage import gaussian_filter1d, median_filter
from scipy.sparse.linalg import spsolve
from scipy.spatial.transform import Rotation

_LANDMARKS = (0, 7, 8, 11, 12, 13, 14, 15, 16, 23, 24, 25, 26, 27, 28, 29, 30, 31, 32)
_SCREEN_SPAN = 1.62
_SIDES = ("Left", "Right")
_UP = np.array([0.0, 1.0, 0.0])
_FWD = np.array([0.0, 0.0, 1.0])
_NAMES = ["Hips", "Spine", "Chest", "Neck", "Head"] + [
    s + j
    for s in _SIDES
    for j in ("Shoulder", "Elbow", "Wrist", "Hip", "Knee", "Ankle", "Toe", "Heel")
]


def _dot(a, b):
    return np.sum(a * b, axis=-1, keepdims=True)


def _unit(v, fallback=_UP):
    length = np.linalg.norm(v, axis=-1, keepdims=True)
    return np.where(length > 1e-8, v / np.maximum(length, 1e-8), fallback)


def _perp(v, axis, fallback=_UP):
    base = np.asarray(fallback) - _dot(fallback, axis) * axis
    other = np.eye(3)[np.argmin(np.abs(axis), axis=-1)]
    base = _unit(base, _unit(other - _dot(other, axis) * axis))
    return _unit(v - _dot(v, axis) * axis, base)


def _quantile(x, weight, frac=0.5, default=0.0):
    x, weight = np.broadcast_arrays(x, weight)
    valid = np.isfinite(x) & (weight > 0)
    if not np.any(valid):
        return default
    order = np.argsort(x[valid])
    mass = np.cumsum(weight[valid][order])
    return float(x[valid][order[np.searchsorted(mass, frac * mass[-1])]])


def _runs(mask):
    edges = np.diff(np.r_[0, np.asarray(mask, dtype=np.int8), 0])
    return zip(np.flatnonzero(edges == 1), np.flatnonzero(edges == -1))


def _blur(x, seconds, dt):
    if len(x) < 2 or seconds < 0.15 * dt:
        return x
    return gaussian_filter1d(x, seconds / dt, axis=0, mode="nearest")


def _velocity(x, t):
    if len(t) < 2:
        return np.zeros_like(x)
    dt = np.median(np.diff(t))
    return np.gradient(_blur(x, 0.045, dt), t, axis=0)


def _accel(t):
    dt = np.diff(t)
    if len(t) < 3:
        return sparse.csc_matrix((0, len(t)))
    scale = 2 / (dt[1:] + dt[:-1])
    a, b = scale / dt[:-1], scale / dt[1:]
    return sparse.diags((a, -a - b, b), [0, 1, 2], (len(t) - 2, len(t)), format="csc")


def _smooth(y, conf, t, hz, tolerance, iterations=3):
    # Vector-valued robust Whittaker filter. Missing samples contribute no data term.
    good = conf > 0.035
    if not np.any(good):
        return np.zeros_like(y)
    interp = np.column_stack([np.interp(t, t[good], v[good]) for v in y.T])
    if len(t) < 3 or good.sum() == 1:
        return interp
    acc = _accel(t)
    penalty = (acc.T @ acc) * (2 * np.pi * hz) ** -4
    band = np.zeros((3, len(t)))
    for i in (1, 2):
        band[i, :-i] = penalty.diagonal(-i)
    diag = penalty.diagonal()
    estimate = median_filter(interp, size=(3, 1), mode="nearest")
    for _ in range(iterations):
        residual = np.linalg.norm(estimate - y, axis=1) / tolerance
        w = np.where(good, conf**2 / (1 + residual**2), 0.0)
        band[0] = diag + w + 1e-6
        estimate = solveh_banded(
            band, w[:, None] * y + 1e-6 * interp, lower=True, check_finite=False
        )
    # Do not extrapolate a velocity indefinitely outside the observed interval.
    estimate[t < t[good][0]] = estimate[good][0]
    estimate[t > t[good][-1]] = estimate[good][-1]
    return estimate


def _read(track):
    fps = float(track["fps"])
    w, h = float(track["width"]), float(track["height"])
    if not np.isfinite([fps, w, h]).all() or min(fps, w, h) <= 0:
        raise ValueError("fps, width and height must be positive")
    frames = track["frames"]
    t = np.asarray([float(fr.get("t", i / fps)) for i, fr in enumerate(frames)])
    if not np.isfinite(t).all() or np.any(np.diff(t) <= 0):
        raise ValueError("Expected strictly increasing frame timestamps")

    def landmarks(key):
        raw = np.zeros((len(t), 33, 4))
        for i, fr in enumerate(frames):
            values = fr.get(key)
            if values is None or len(values) == 0:
                continue
            data = np.asarray(values, dtype=float)
            if data.shape != (33, 4):
                raise ValueError(
                    f"Frame {i}: expected {key} landmarks shaped (33,4) or []"
                )
            raw[i] = data
        raw[~np.isfinite(raw).all(axis=2)] = 0
        return raw[:, :, :3], raw[:, :, 3].clip(0, 1)

    xyz, wc = landmarks("world")
    xy, ic = landmarks("image")
    xy = (xy[:, :, :2] - 0.5) * np.array([w, -h])
    xyz *= np.array([1.0, -1.0, -1.0])
    return fps, t, xyz, wc, xy, ic, max(w, h)


def _filter_landmarks(t, xyz, wc, xy, ic, pixels):
    if not (wc[:, 23] > 0.035).any() or not (wc[:, 24] > 0.035).any():
        raise ValueError("No usable 3D pelvis observations")
    for j in _LANDMARKS:
        hz = 4.5 if j in (0, 7, 8, 11, 12, 23, 24) else 6.1
        xyz[:, j] = _smooth(xyz[:, j], wc[:, j], t, hz, 0.046)
        xy[:, j] = _smooth(xy[:, j], ic[:, j], t, hz, 0.013 * pixels)
    xyz -= xyz[:, 23:25].mean(axis=1, keepdims=True)


def _camera(p, wc, im, ic, t, pixels, focal_hint=None):
    # With +Z toward the viewer, u*(D/f) - u*z*(1/f) = X + x.
    # Eliminate each frame's translation and inverse scale before fitting one focal length.
    ids = _LANDMARKS
    point = p[:, ids]
    uv = im[:, ids] / pixels
    u_z = -uv * point[:, :, 2:3]
    confidence = np.minimum(wc[:, ids], ic[:, ids])
    prior = confidence**2 * np.array(
        [
            0.3,
            0.35,
            0.35,
            1,
            1,
            0.6,
            0.6,
            0.4,
            0.4,
            2,
            2,
            1,
            1,
            1,
            1,
            0.55,
            0.55,
            0.45,
            0.45,
        ]
    )
    weight = prior.copy()

    def mean(v):
        return (v * weight[:, :, None]).sum(axis=1, keepdims=True) / np.maximum(
            1e-10, weight.sum(axis=1)[:, None, None]
        )

    def inner(a, b):
        return np.sum(a * b * weight[:, :, None], axis=(1, 2))

    for _ in range(4):
        a, b, d = (v - mean(v) for v in (uv, u_z, point[:, :, :2]))
        denom = np.maximum(inner(a, a), 1e-10)
        bp = b - (inner(a, b) / denom)[:, None, None] * a
        dp = d - (inner(a, d) / denom)[:, None, None] * a
        strength = inner(bp, bp).sum()
        k = float(inner(bp, dp).sum() / max(strength, 1e-10))
        k = np.clip(k, 0.0, 2.4)
        scale = inner(a, d - b * k) / denom
        offset = mean(uv * scale[:, None, None] + u_z * k - point[:, :, :2])
        residual = uv * scale[:, None, None] + u_z * k - point[:, :, :2] - offset
        weight = prior / (1 + np.sum(residual**2, axis=2) / 0.033**2)
    ok = (scale > 0.3) & (scale < 150) & (weight.sum(axis=1) >= 1.2)
    conf = np.minimum(1.0, weight.sum(axis=1) / 6) * ok
    perspective = bool(k > 0.16 and strength > 2e-5 * max(ok.sum(), 1))
    # Hip-relative monocular depths can be strongly foreshortened. Marginal
    # parallax in those joints makes the focal length ill-conditioned. Avoid
    # amplifying jitter in inverse scale into metres of fictitious motion.
    residual_m = np.sqrt(
        (weight * np.sum(residual**2, axis=2)).sum() / max(1.0, weight.sum())
    )
    uncertain = bool(perspective and (k < 0.47 or residual_m > 0.036))
    if (uncertain or focal_hint is not None) and ok.any():
        if focal_hint is not None:
            if (
                not np.isfinite(focal_hint)
                or not 0.18 * pixels <= focal_hint <= 12 * pixels
            ):
                raise ValueError("focal_px")
            k = pixels / focal_hint
        else:
            k = np.clip(k, 0.84, 1.8)
        scale = inner(a, d - b * k) / denom
        perspective = True
    camera = np.zeros((len(t), 3))
    if ok.any():
        mid = _quantile(scale, conf)
        if perspective:
            scale = _smooth(scale[:, None], conf, t, 2.0, max(0.05, 0.035 * mid))[:, 0]
        else:
            scale = np.full(len(t), mid)
            k = 0.0
        xy = mean(uv * scale[:, None, None] + u_z * k - point[:, :, :2])[:, 0]
        hips = slice(ids.index(23), ids.index(24) + 1)
        observed = (
            uv[:, hips] * scale[:, None, None] + u_z[:, hips] * k - point[:, hips, :2]
        ).mean(axis=1)
        blend = 0.7 * np.min(confidence[:, hips], axis=1) ** 2
        blend /= 1 + np.sum((observed - xy) ** 2, axis=1) / 0.055**2
        xy += (observed - xy) * blend[:, None]
        camera[:, :2] = _smooth(xy, conf, t, 4.5, 0.045)
        if perspective:
            camera[:, 2] = -scale / k
    camera[:, [0, 2]] -= camera[0, [0, 2]]
    return (
        camera,
        conf,
        (float(pixels / k) if perspective and ok.any() else None),
        uncertain,
    )


class _Leg(NamedTuple):
    lengths: tuple[float, float]
    forward: np.ndarray
    ankle: np.ndarray
    axis: np.ndarray
    up: np.ndarray
    sole: float
    along: float
    height: float

    def rotate(self, rotation):
        return self._replace(
            forward=self.forward @ rotation.T,
            ankle=self.ankle @ rotation.T,
            axis=self.axis @ rotation.T,
            up=self.up @ rotation.T,
        )


def _bones(p, wc, dt):
    # Median segment lengths are constant for the clip. One rigid triangle per foot
    # preserves both ankle offsets while letting either heel or toe act as a pivot.
    def length(i, j, default):
        return _quantile(
            np.linalg.norm(p[:, i] - p[:, j], axis=1),
            np.minimum(wc[:, i], wc[:, j]) ** 2,
            default=default,
        )

    def size(v, default):
        return v if 0.25 * default < v < 2.5 * default else default

    hip_axis = _unit(p[:, 23] - p[:, 24], [1.0, 0.0, 0.0])
    shoulder_axis = _unit(p[:, 11] - p[:, 12], hip_axis)
    upper = (p[:, 11] + p[:, 12]) * 0.5
    spine = _unit(upper)
    fwd = _unit(np.cross(hip_axis, spine), _FWD)
    shoulder_fwd = _unit(np.cross(shoulder_axis, spine), fwd)
    torso = size(
        _quantile(np.linalg.norm(upper, axis=1), np.minimum(wc[:, 11], wc[:, 12]) ** 2),
        0.51,
    )
    hw = 0.5 * size(length(23, 24, 0.21), 0.21)
    sw = 0.5 * size(length(11, 12, 0.38), 0.38)
    chest = torso * spine
    neck = chest + 0.16 * torso * spine
    ear = 0.5 * (p[:, 7] + p[:, 8])
    if not np.any(np.minimum(wc[:, 7], wc[:, 8]) > 0.035):
        ear = (
            p[:, 0] - 0.10 * shoulder_fwd
            if np.any(wc[:, 0] > 0.035)
            else neck + 0.15 * spine
        )
    head_len = size(
        _quantile(
            np.linalg.norm(ear - neck, axis=1), np.maximum(wc[:, 0], wc[:, 7]) ** 2
        ),
        0.15,
    )
    out = {
        "Hips": np.zeros_like(chest),
        "Spine": 0.48 * chest,
        "Chest": chest,
        "Neck": neck,
        "Head": neck + head_len * _unit(ear - neck, spine),
    }
    legs, arms, feet, weights = [], [], [], []
    for i, side in enumerate(_SIDES):
        sign = 1 - 2 * i
        hip = out[side + "Hip"] = sign * hw * hip_axis
        out[side + "Shoulder"] = chest + sign * sw * shoulder_axis
        arms.append(
            (
                size(length(11 + i, 13 + i, 0.30), 0.30),
                size(length(13 + i, 15 + i, 0.26), 0.26),
                -shoulder_fwd,
            )
        )
        lengths = (
            size(length(23 + i, 25 + i, 0.44), 0.44),
            size(length(25 + i, 27 + i, 0.43), 0.43),
        )
        ankle, heel, toe = p[:, 27 + i], p[:, 29 + i], p[:, 31 + i]
        ankle_ok, heel_ok, toe_ok = [np.any(wc[:, j + i] > 0.035) for j in (27, 29, 31)]
        if not ankle_ok:
            ankle = hip - 0.96 * sum(lengths) * spine
        if not heel_ok:
            heel = ankle - 0.055 * fwd - 0.075 * spine
        if not toe_ok:
            toe = ankle + 0.17 * fwd - 0.075 * spine
        axis = _unit(_blur(toe - heel, 0.022, dt), fwd)
        local_up = _perp(_blur(ankle - heel, 0.028, dt), axis, spine)
        foot_w = np.minimum(wc[:, 29 + i], wc[:, 31 + i]) ** 2
        L = size(length(29 + i, 31 + i, 0.225), 0.225)
        along = np.clip(
            _quantile(_dot(ankle - heel, axis)[:, 0], foot_w, default=0.055),
            0.025 * L,
            0.65 * L,
        )
        high = np.clip(
            _quantile(_dot(ankle - heel, local_up)[:, 0], foot_w, default=0.075),
            0.08 * L,
            0.75 * L,
        )
        origin = 0.55 * (ankle - along * axis - high * local_up) + 0.225 * (
            heel + toe - L * axis
        )
        ankle = origin + along * axis + high * local_up
        legs.append(_Leg(lengths, fwd, ankle, axis, local_up, L, along, high))
        feet.extend([origin, origin + L * axis])
        weights.extend([wc[:, 29 + i], wc[:, 31 + i]])
    return out, arms, legs, np.stack(feet, axis=1), np.stack(weights, axis=1)


def _floor(points, weight, t, scale, known=None, roll=None):
    # Fit the low, slow part of the heel/toe cloud. The slope prior matters for narrow tracks.
    y = points[:, :, 1]
    height = (y - y.min(axis=1, keepdims=True)) / scale
    speed = np.linalg.norm(_velocity(points, t), axis=2) / scale
    near = np.exp(-0.5 * (height / 0.036) ** 2)
    if known is not None:
        near = 0.08 * near + known
    w0 = near * weight**2 / (1 + (speed / 0.48) ** 2)
    if roll is not None and known is not None:
        w0 = weight**2 * known
    if w0.sum() <= 1e-6:
        w0 = np.exp(-0.5 * (height / 0.04) ** 2)
    xz = points[:, :, [0, 2]].reshape(-1, 2)
    y, w0 = y.ravel(), w0.ravel()
    w = w0.copy()
    for _ in range(6):
        center = np.average(xz, axis=0, weights=w)
        A = xz - center
        normal = np.einsum("ti,t,tj->ij", A, w, A)
        rhs = np.einsum("ti,t,t->i", A, w, y)
        if roll is None:
            normal += np.eye(2) * w.sum() * (0.032 * scale) ** 2
        else:
            # A narrow path cannot identify both slopes. Constrain roll more
            # strongly than pitch using the observed upright direction.
            prior = np.diag([0.9**2, 0.1**2]) * w.sum() * scale**2
            normal += prior
            rhs[0] -= prior[0, 0] * np.tan(roll)
        slopes = np.linalg.solve(normal, rhs)
        slopes *= min(1.0, 0.64 / max(1e-8, np.linalg.norm(slopes)))
        heights = y - np.einsum("ij,j->i", xz, slopes)
        intercept = _quantile(heights, w, 0.45)
        residual = (heights - intercept) / scale
        w = w0 / (1 + (residual / 0.035) ** 2)
    n = _unit(np.array([-slopes[0], 1.0, -slopes[1]]))
    cross = np.cross(n, _UP)
    rot = Rotation.from_rotvec(
        cross * np.arccos(np.clip(n[1], -1.0, 1.0)) / max(1e-10, np.linalg.norm(cross))
    ).as_matrix()
    return rot, float(intercept * n[1])


def _contacts(points, weight, t, dt, scale, depth_known, has_image=True):
    # Independent heel/toe two-state paths; switching has a finite cost in seconds.
    y = points[:, :, 1] / scale
    rel = np.maximum(0.0, y - y.min(axis=1, keepdims=True))
    v = _velocity(points, t) / scale
    if not depth_known:
        v[:, :, 2] *= 0.08
    if not has_image:
        v[:, :, 0] *= 0.08
        v[:, :, 1] *= 0.65
    speed = np.sqrt(v[:, :, 0] ** 2 + v[:, :, 2] ** 2)
    vertical = np.abs(v[:, :, 1])
    cost = (
        0.55 * (np.maximum(y, 0) / 0.053) ** 2
        + 0.45 * (rel / 0.043) ** 2
        + 0.56 * (speed / 0.46) ** 2
        + 0.44 * (vertical / 0.26) ** 2
    )
    return _contact_path(cost, weight, t, dt)


def _contact_path(cost, weight, t, dt):
    conf = _blur(weight, 0.04, dt)
    evidence = np.clip(1.0 - cost, -3.0, 1.0) * np.clip(conf * 1.6, 0.10, 1.0)
    for m in range(4):
        for a, b in _runs(conf[:, m] < 0.08):
            if (t[b - 1] - t[a]) + dt > 0.25 or a == 0 or b == len(t):
                evidence[a:b, m] = -1
            else:
                evidence[a:b, m] = 0.0
    switch = 0.043 / dt
    state = np.zeros((4, 2))
    prev = np.zeros((len(t), 4, 2), np.int8)
    for k in range(len(t)):
        delta = state[:, 1] - state[:, 0]
        prev[k, :, 0] = delta > switch
        prev[k, :, 1] = delta > -switch
        state = np.column_stack(
            (
                np.maximum(state[:, 0], state[:, 1] - switch),
                np.maximum(state[:, 1], state[:, 0] - switch) + evidence[k],
            )
        )
    choice = np.argmax(state, axis=1)
    mask = np.zeros((len(t), 4), bool)
    for k in range(len(t) - 1, -1, -1):
        mask[k] = choice
        choice = prev[k, np.arange(4), choice]
    return mask


def _screen_support(im, ic, feet, t, dt, scale, foot_w):
    # In a stationary camera a planted heel or toe stays at the same
    # image location even when monocular metric depth is unobservable.
    ids = [29, 31, 30, 32]
    coords = im[:, ids]
    height = im[:, 0, 1] - np.min(coords[:, :, 1], axis=1)
    visible = ic[:, 0] > 0.15
    if not visible.any():
        return np.zeros(foot_w.shape, bool)
    norm = np.median(height[visible])
    if norm < 12:
        return np.zeros(foot_w.shape, bool)
    metres = _SCREEN_SPAN / np.clip(_blur(height, 0.12, dt), norm * 0.5, norm * 2.0)
    speed = np.linalg.norm(_velocity(coords, t), axis=2) * metres[:, None]
    rise = (feet[:, :, 1] - feet[:, :, 1].min(axis=1, keepdims=True)) / scale
    height_px = (coords[:, :, 1] - coords[:, :, 1].min(1, keepdims=True)) * metres[
        :, None
    ]
    cost = (
        0.80 * (speed / 0.57) ** 2
        + 0.11 * (rise / 0.069) ** 2
        + 0.09 * (height_px / 0.093) ** 2
    )
    return _contact_path(cost, np.minimum(foot_w, ic[:, ids]), t, dt)


def _gait_path(t, cam, im, ic, feet, foot_w, scale, mask, conf):
    """Recover cadence when foreshortening makes both feet look stationary.

    For straight, periodic motion, separation of the two feet approximates
    an oscillator. A forward-moving shoe is in swing when its aperture
    increases. Decline the prior for turns and low-coherence movement.
    """
    if t[-1] - t[0] < 1.55 or len(t) < 25:
        return None
    span = t[-1] - t[0]
    ok = conf > 0.15
    if ok.sum() < max(0.64 * len(t), 20):
        return None
    pos = cam[:, [0, 2]]
    tau = t - np.mean(t[ok])
    direction = (tau[ok, None] * (pos[ok] - np.mean(pos[ok], axis=0))).sum(0) / np.sum(
        tau[ok] ** 2
    )
    speed = np.linalg.norm(direction)
    if not 0.34 * scale < speed < 3.4 * scale:
        return None
    centered = pos[ok] - np.mean(pos[ok], axis=0)
    loss = np.linalg.norm(centered - tau[ok, None] * direction, axis=1)
    if np.quantile(loss, 0.8) > max(0.21 * scale, 0.14 * speed * span):
        return None
    direction /= speed
    ids = [29, 31, 30, 32]
    observed = im[:, ids].reshape(len(t), 2, 2, 2).mean(2)
    height = im[:, 7:9, 1].mean(1) - im[:, ids, 1].min(1)
    unit = _SCREEN_SPAN / np.clip(height, 24, None)
    world = feet.reshape(len(t), 2, 2, 3).mean(2)
    x = unit * (observed[:, 0, 0] - observed[:, 1, 0])
    depth = world[:, 0, 2] - world[:, 1, 2]
    sep = (direction[0] * x + direction[1] * depth) / scale
    w = np.minimum(foot_w, ic[:, ids]).reshape(len(t), 2, 2).mean(2).min(1) * ok
    if w.sum() < 0.23 * len(t):
        return None
    a = sep - np.average(sep, weights=w)
    energy = np.sum(a * a * w)
    if energy / w.sum() < 0.005:
        return None
    # Use a bounded frequency grid. Correlation at arbitrary timestamps
    # tolerates dropped frames and does not require resampling the track.
    freq = np.linspace(max(1.7 / span, 0.55), 1.85, 96)
    phase = 2.0 * np.pi * freq[:, None] * tau
    cos = np.cos(phase)
    sin = np.sin(phase)
    u = 2 * np.einsum("kt,t->k", cos, w * a) / w.sum()
    v = 2 * np.einsum("kt,t->k", sin, w * a) / w.sum()
    err = ((u[:, None] * cos + v[:, None] * sin - a) ** 2 * w).sum(1) / energy
    k = int(np.argmin(err))
    if err[k] > 0.5:
        return None
    theta = phase[k] - np.arctan2(v[k], u[k])
    angle = theta[:, None] + np.array([0.15, -0.15, 0.15 + np.pi, -0.15 + np.pi])
    # Estimate phase offset from the observed time series of shoe speeds.
    swing = np.linalg.norm(_velocity(im[:, ids], t), axis=2) * unit[:, None]
    swing = swing.reshape(len(t), 2, 2).mean(2)
    signal = np.clip((swing[:, 1] - swing[:, 0]) / (0.18 + swing.mean(1)), -1, 1)
    profile = mask.reshape(len(t), 2, 2).mean(2)
    diff = profile[:, 0] - profile[:, 1]
    wave = (signal + diff) * w
    correction = np.arctan2(np.sum(wave * np.cos(theta)), np.sum(wave * np.sin(theta)))
    if abs(correction) > 1.35:
        return None
    # A high-coherence aperture in a profile view provides an absolute
    # timing cue. Prefer observed swing near the optical axis.
    side = abs(direction[0])
    angle += correction * np.clip(1.22 - side, 0.25, 1.0)
    active = np.sin(angle)
    both = mask.reshape(len(t), 2, 2).any(2)
    stance = both.mean(0)
    flight = (~both.any(1)).mean()
    longest = (
        max([0] + [t[b - 1] - t[a] for j in range(2) for a, b in _runs(both[:, j])])
        * freq[k]
    )
    if (
        0.46 <= stance.min()
        and stance.max() <= 0.7
        and flight < 0.09
        and longest < 0.79
    ):
        return None
    candidate = (active > -0.08) | (mask & (active > -0.40))
    if speed > 2.35 * scale:
        return None
    for lo, hi in _runs(w < 0.10):
        if t[hi - 1] - t[lo] > 0.22:
            candidate[lo:hi] = False
    return candidate, float(freq[k]), float(1.0 - err[k])


def _home_support(im, ic, weight, t, dt, conf):
    """Infer recurrent stance locations only for actions performed in a small area.

    A raised foot held motionless can look exactly like a planted foot from
    one angle. Compare it with its *own* observed support locations instead
    of just the opposite sole (which may be closer to the camera).
    """
    ids = [29, 31, 30, 32]
    strong = conf > 0.25
    if t[-1] - t[0] < 2 or strong.mean() < 0.74:
        return None
    hip = im[:, 23:25].mean(1)
    height = im[:, 7:9, 1].mean(1) - im[:, ids, 1].min(1)
    typical = np.quantile(height[strong], 0.66)
    if typical < 60:
        return None
    unit = _SCREEN_SPAN / typical
    feet = im[:, ids] * unit
    floor = np.median(feet[strong], axis=0)
    d = feet - floor
    dist = np.linalg.norm(d, axis=2)
    known = (dist < 0.105) & (ic[:, ids] > 0.35)
    # A repeated walk across the screen must not be mistaken for a held pose.
    if (
        np.min(known.mean(axis=0)) < 0.44
        or np.ptp(np.percentile(hip[strong, 0], [5, 95])) * unit > 0.46
    ):
        return None
    if np.mean(known.reshape(len(t), 2, 2).any(2).all(1)) < 0.22:
        return None
    if (
        np.percentile(height[strong], 90) - np.percentile(height[strong], 10)
    ) * unit > 0.46:
        return None
    for j in range(4):
        floor[j] = np.median(feet[known[:, j], j], axis=0)
    offset = feet - floor
    dist = np.linalg.norm(offset, axis=2)
    speed = np.linalg.norm(_velocity(feet, t), axis=2)
    # A brief deviation can be a step. Disambiguate held limbs by also
    # requiring evidence that the performer returns to the two home zones.
    nearest = dist.reshape(len(t), 2, 2).min(2)
    moved = np.repeat(nearest, 2, axis=1)
    cost = (
        0.44 * (np.maximum(0.0, dist - 0.026) / 0.112) ** 2
        + 0.69 * (moved / 0.152) ** 2
        + 0.44 * (speed / 0.85) ** 2
    )
    mask = _contact_path(cost, np.minimum(weight, ic[:, ids]), t, dt)
    if mask.any(1).mean() < 0.68:
        return None
    # In this case a change in standing height mostly represents articulation.
    # Do not turn a crouch into rapid motion along the optical axis.
    upright = known.all(1) & strong
    if upright.sum() < 5:
        return None
    up = im[:, 11:13].mean(1) - im[:, 27:29].mean(1)
    roll = np.median(np.arctan2(up[upright, 0], up[upright, 1]))
    if abs(roll) > 0.55:
        return None
    return mask, unit, roll


def _static_camera(im, unit, roll, feet, guess, t, conf):
    rot = Rotation.from_rotvec([0.0, 0.0, roll]).as_matrix()
    hip = im[:, 23:25].mean(1)
    planar = np.column_stack((hip * unit, np.zeros(len(t)))) @ rot.T
    local = feet @ rot.T
    height = (planar[:, None, 1] + local[:, :, 1])[guess]
    planar[:, 1] -= np.median(height)
    planar[:, 0] -= planar[0, 0]
    flat = (guess[:, :2].any(1) & guess[:, 2:].any(1)) & (conf > 0.2)
    # Relative ankle depth contains useful forward lean even when the
    # image-space centroid is almost stationary.
    foot_depth = local[:, :, 2].mean(1)
    depth_ref = np.median(foot_depth[flat]) if flat.any() else 0.0
    planar[:, 2] = np.clip(depth_ref - foot_depth, -0.28, 0.28) * 0.52
    planar = _smooth(planar, conf, t, 5.0, 0.09)
    return planar, rot


def _normal_lens_px(width, height):
    # Log midpoint of the long-edge and frame-diagonal lens priors.
    return float(np.sqrt(max(width, height) * np.hypot(width, height)))


def _screen_projection(track, t, p, im, ic, legs, conf):
    """Fallback for unreliable 3D depth with a static, uncalibrated camera."""
    ids = [29, 31, 30, 32]

    def mid(a, j):
        return a[:, j : j + 2].mean(axis=1)

    ear, shoulder, hip, ankle = (mid(im, j) for j in (7, 11, 23, 27))
    # Robust roll from the long body axis, less sensitive to gait than the head.
    vertical = shoulder - ankle
    roll = _quantile(
        np.arctan2(vertical[:, 0], vertical[:, 1]),
        conf * ic[:, [11, 12, 27, 28]].min(axis=1),
    )
    if abs(roll) > np.pi / 4:
        return None
    up = np.array([np.sin(roll), np.cos(roll)])
    low = np.einsum("tij,j->ti", im[:, ids], up).min(axis=1)
    spans = np.column_stack(
        (
            np.einsum("ti,i->t", ear, up) - low,
            np.einsum("ti,i->t", shoulder, up) - low,
            np.einsum("ti,i->t", (ear - ankle), up),
            np.einsum("ti,i->t", (ear - hip), up),
            np.einsum("ti,i->t", (shoulder - hip), up),
        )
    )
    weight = conf * np.minimum(ic[:, 7:9].mean(axis=1), ic[:, ids].max(axis=1))
    valid = (spans.min(axis=1) > 6) & (weight > 0.2)
    if valid.sum() < max(5, len(t) // 2):
        return None

    # Monocular scale is ambiguous. Shrink the measured straight-chain length
    # toward the existing screen-support span, with a bounded log-scale change.
    head = mid(p, 7)
    chest = mid(p, 11)
    length = np.median(
        (np.linalg.norm(head - chest, axis=1) + np.linalg.norm(chest, axis=1))[valid]
    )
    length += np.mean([sum(leg.lengths) + leg.height for leg in legs])
    gain = np.clip(_SCREEN_SPAN / length, 0.84, 1.18) ** 0.8
    # Correct a contracted stance before attributing a change of span to depth.
    extent = np.einsum("ti,i->t", head[:, :2], up) - np.einsum(
        "tij,j->ti", p[:, ids, :2], up
    ).min(axis=1)
    fraction = np.clip(extent / length, 0.5, 1.0)
    # Downweight small flexion changes at the scale of detector noise.
    bend = 1.0 - fraction
    spans[:, :3] /= (1.0 - bend * np.minimum(1.0, bend / 0.10))[:, None]
    typical = np.median(spans[valid], axis=0)
    q = gain * length / typical[0] * np.median(typical / np.maximum(spans, 1.0), axis=1)
    q = _smooth(q[:, None], weight * valid, t, 0.5, 0.04 * np.median(q[valid]))[:, 0]
    # q = distance / focal in metres per pixel. Reproject the support rays
    # with the same camera and the landmarks' relative forward offsets.
    focal = _normal_lens_px(float(track["width"]), float(track["height"]))
    cam = np.column_stack((_smooth(hip * q[:, None], conf, t, 4.0, 0.05), -focal * q))
    ray = q[:, None] - p[:, ids, 2] * gain / focal
    if ray.min() <= 0:
        return None
    ground = np.dstack((im[:, ids] * ray[:, :, None], -focal * ray))
    origin = cam[0] * [1.0, 0.0, 1.0]
    return cam - origin, focal, float(gain), ground - origin, roll


def _trajectory(
    t, image, conf, local, contacts, weight, scale, depth_known, grounded, optical=False
):
    # Variables are all root translations and one free anchor per contact interval.
    # Each foot row enforces root[t] - anchor[event] = -local[t,marker].
    count = len(t)
    ids = np.full(contacts.shape, -1, dtype=int)
    events = 0
    for j in range(4):
        for start, end in _runs(contacts[:, j]):
            ids[start:end, j] = events
            events += 1
    rid, mark = np.where(contacts)
    eid = ids[rid, mark]
    contact = sparse.coo_matrix(
        (np.ones(len(rid)), (np.arange(len(rid)), rid)), shape=(len(rid), count)
    ).tocsc()
    anchor = sparse.coo_matrix(
        (-np.ones(len(rid)), (np.arange(len(rid)), eid)), shape=(len(rid), events)
    ).tocsc()
    horizontal = sparse.hstack((contact, anchor), format="csc")
    d2 = _accel(t)
    penalty = (0.007**2) * (d2.T @ d2)
    if count > 1:
        rate = 1 / np.diff(t)
        d1 = sparse.diags((-rate, rate), (0, 1), shape=(count - 1, count), format="csc")
        penalty += 0.00013 * (d1.T @ d1)
    path = image.copy()
    span = np.ptp(image[:, 2]) / scale
    depth_weight = 0.16 / (1 + (span / 1.3) ** 2) + 0.009 if depth_known else 0.0
    for dim in range(3):
        pin_y = grounded and dim == 1
        B = contact if pin_y else horizontal
        support = np.maximum(0.12, weight[rid, mark]) ** 2 * [4.0, 3.0, 8.0][dim]
        data = -local[rid, mark, dim]
        w = conf**2 * [5.0, 7.0, depth_weight][dim]
        if optical and dim == 2:
            # Trust the smooth span trend over foreshortened relative foot Z.
            w = 2.0 * conf**2
            support = 0.25 * np.maximum(0.12, weight[rid, mark]) ** 2
        if not grounded and dim != 2:
            support *= 3.0
            w *= 0.4
        if not np.any(w):
            w[0] = 1e-4 if pin_y else 1.0
        # Regularize the translation gauge when image evidence is missing.
        prior = penalty + sparse.diags(w + 1e-10)
        if not pin_y and events:
            prior = sparse.block_diag(
                (prior, sparse.csc_matrix((events, events))), format="csc"
            )
        rhs = np.zeros(B.shape[1])
        rhs[:count] = w * image[:, dim]
        robust = support
        for _ in range(3):
            weighted = B.T @ sparse.diags(robust, shape=(len(rid), len(rid)))
            solution = spsolve((prior + weighted @ B).tocsc(), rhs + weighted @ data)
            robust = support / np.sqrt(
                1 + ((B @ solution - data) / (0.024 * scale)) ** 2
            )
        path[:, dim] = solution[:count]
    return path


def _extend(values, mask, t, fade=0.095):
    # Taper corrections into the flight phase without averaging away the planted frames.
    ids = np.flatnonzero(mask)
    if not len(ids):
        return np.zeros_like(values)
    index = np.searchsorted(ids, np.arange(len(t)))
    a, b = ids[np.maximum(0, index - 1)], ids[np.minimum(index, len(ids) - 1)]
    dist = np.minimum(np.abs(t - t[a]), np.abs(t - t[b]))
    w = np.clip(1 - dist / fade, 0, 1)
    w = w * w * (3 - 2 * w)
    offsets = np.column_stack([np.interp(t, t[ids], v[ids]) for v in values.T])
    return w[:, None] * offsets


def _plant(leg, root, mask, weight, t, *, soften=False):
    _, _, ankle, axis, up, length, along, high = leg
    pos = root + ankle
    heel = pos - along * axis - high * up
    toe = heel + length * axis
    planted = mask.any(axis=1)
    flat = mask.all(axis=1)
    locked_axis = axis.copy()
    locked_heel = heel.copy()
    # Each flat interval has its own heading. A toe pivot can therefore end
    # with the heel planted somewhere different, without moving the toe.
    for a, b in _runs(flat):
        h = np.average(
            axis[a:b], axis=0, weights=np.maximum(0.1, weight[a:b].min(axis=1))
        )
        h[1] = 0.0
        locked_axis[a:b] = _unit(h, _FWD)
    locked_axis[mask[:, 0], 1] = np.maximum(0.0, locked_axis[mask[:, 0], 1])
    locked_axis[mask[:, 1], 1] = np.minimum(0.0, locked_axis[mask[:, 1], 1])
    locked_axis = _unit(locked_axis, _FWD)

    if soften:
        from .heading import pivot

        axis = locked_axis = pivot(axis, locked_axis, mask, t)

    # Split if neither marker stays in contact from one sample to the next.
    connected = np.any(mask[1:] & mask[:-1], axis=1)
    starts = np.flatnonzero(planted & ~np.r_[False, connected])
    ends = 1 + np.flatnonzero(planted & ~np.r_[connected, False])
    for a, b in zip(starts, ends):
        d = locked_axis[a:b]
        offset = np.zeros_like(d)
        toe_fixed = mask[a : b - 1, 1] & mask[a + 1 : b, 1]
        offset[1:] = np.cumsum(
            -length * np.diff(d, axis=0) * toe_fixed[:, None], axis=0
        )
        offset[:, 1] = np.maximum(0.0, -length * d[:, 1])
        w = np.maximum(0.1, weight[a:b]) * mask[a:b]
        observed = (heel[a:b] - offset) * w[:, 0:1] + (
            toe[a:b] - length * d - offset
        ) * w[:, 1:2]
        anchor = observed.sum(axis=0) / w.sum()
        anchor[1] = 0.0
        locked_heel[a:b] = anchor + offset
    direction = _unit(axis + _extend(locked_axis - axis, planted, t), axis)
    upright = _perp(np.broadcast_to(_UP, axis.shape), direction, up)
    normal = _perp(up + _extend(upright - up, planted, t), direction, upright)
    target = locked_heel + along * direction + high * normal
    pos += _extend(target - pos, planted, t)
    heel_off = -along * direction - high * normal
    toe_off = heel_off + length * direction
    pos[:, 1] = np.maximum(pos[:, 1], -np.minimum(heel_off[:, 1], toe_off[:, 1]))
    return pos, heel_off, toe_off


def _ik(start, target, pole, lengths, fallback, dt, *, solved_pole=False, elbow=False):
    # Two-sphere intersection. A pole hint stabilizes the bend plane at full extension.
    a, b = lengths
    direct = target - start
    axis = _unit(direct, -_UP)
    reach = np.clip(
        np.linalg.norm(direct, axis=1, keepdims=True), abs(a - b) + 1e-6, a + b - 1e-6
    )
    along = (a * a - b * b + reach**2) / (2 * reach)
    radius = np.sqrt(np.maximum(0, a * a - along**2))
    bend = pole - start
    bend = bend - _dot(bend, axis) * axis
    length = np.linalg.norm(bend, axis=1, keepdims=True)
    hint = _perp(fallback, axis, _FWD)
    if solved_pole:
        # At extension, small projection errors can flip the pole 180°.
        # Express knee bend in the moving pelvis frame. Suppress a reversed
        # estimate and fade its influence when the flexion plane collapses.
        hinge = _unit(np.cross(_UP, fallback), [1.0, 0.0, 0.0])
        sagittal = _unit(np.cross(axis, hinge), hint)
        across = np.cross(axis, sagittal)
        x = _dot(bend, across)
        z = _dot(bend, sagittal)
        soft = (a + b) * 0.04
        confidence = np.clip((z + soft) / (2 * soft), 0.0, 1.0)
        theta = np.arctan2(x, np.maximum(z, soft))
        turn = _blur(0.78 * np.tanh(theta / 0.78) * confidence, 0.05, dt)
        bend = np.cos(turn) * sagittal + np.sin(turn) * across
    elif elbow:
        from .heading import elbow_plane

        bend = elbow_plane(axis, bend, hint, a + b, dt)
    else:
        bend = _blur(bend + np.maximum(0.032 - length, 0.0) * hint, 0.031, dt)
    bend = _perp(bend, axis, hint)
    return start + axis * along + bend * radius, start + axis * reach


def _kinematics(
    t,
    dt,
    root,
    body,
    arms,
    legs,
    raw,
    mask,
    weight,
    stabilize,
    scale,
    *,
    anchor_fit=False,
):
    targets = []
    lower = np.zeros(len(t))
    for i, side in enumerate(_SIDES):
        leg = legs[i]
        if stabilize:
            sl = slice(2 * i, 2 * i + 2)
            target, heel, toe = _plant(
                leg, root, mask[:, sl], weight[:, sl], t, soften=anchor_fit
            )
            h = root + body[side + "Hip"] - target
            permitted = np.sqrt(
                np.maximum(
                    0.0,
                    (sum(leg.lengths) - 2e-6) ** 2 - np.sum(h[:, [0, 2]] ** 2, axis=1),
                )
            )
            lower = np.maximum(
                lower, np.where(mask[:, sl].any(axis=1), h[:, 1] - permitted, 0.0)
            )
        else:
            heel = -leg.along * leg.axis - leg.height * leg.up
            toe = heel + leg.sole * leg.axis
            target = root + leg.ankle
        targets.append((target, heel, toe))
    if stabilize and anchor_fit:
        from .trajectory import fit

        root, targets, raw = fit(t, root, body, legs, targets, mask, scale, raw)
    elif stabilize:
        lower = np.minimum(0.09 * scale, np.maximum(lower, _blur(lower, 0.035, dt)))
        root = root.copy()
        root[:, 1] -= lower
    out = {k: v + root for k, v in body.items()}
    for i, side in enumerate(_SIDES):
        a, b, hint = arms[i]
        arm = _ik(
            out[side + "Shoulder"],
            root + raw[:, 15 + i],
            root + raw[:, 13 + i],
            (a, b),
            hint,
            dt,
            elbow=stabilize and anchor_fit,
        )
        out[side + "Elbow"], out[side + "Wrist"] = arm
        target, heel, toe = targets[i]
        leg = legs[i]
        knee, ankle = _ik(
            out[side + "Hip"],
            target,
            root + raw[:, 25 + i],
            leg.lengths,
            leg.forward,
            dt,
            solved_pole=stabilize and anchor_fit,
        )
        out[side + "Knee"], out[side + "Ankle"] = knee, ankle
        out[side + "Heel"], out[side + "Toe"] = ankle + heel, ankle + toe
    return out


def solve(track: dict, *, stabilize=True, focal_px=None) -> dict:
    """Return Y-up metres, X right, +Z toward camera and initial hip XZ at zero.

    Contacts are Left, Right. Diagnostic marker intervals are half-open frame ranges.
    stabilize=False keeps the same filtering, floor estimate and fixed lengths but
    uses the image path and skips final contact constraints and foot locking.
    """
    fps, t, p, wc, im, ic, pixels = _read(track)
    if not len(t):
        return {
            "t": t,
            "fps": fps,
            "joints": {k: np.empty((0, 3)) for k in _NAMES},
            "contacts": np.empty((0, 2), bool),
            "diagnostics": {"frames": 0},
        }
    dt = float(np.median(np.diff(t))) if len(t) > 1 else 1 / fps
    _filter_landmarks(t, p, wc, im, ic, pixels)
    image, conf, focal, uncertain = _camera(p, wc, im, ic, t, pixels, focal_px)
    body, arms, legs, feet, foot_w = _bones(p, wc, dt)
    scale = np.clip(sum(sum(leg.lengths) for leg in legs) / 1.74, 0.45, 1.7)
    has_depth = focal is not None

    def level(x, r, d):
        return x @ r.T - d * _UP

    rot, offset = _floor(feet + image[:, None], foot_w, t, scale)
    guess = _contacts(
        level(feet + image[:, None], rot, offset),
        foot_w,
        t,
        dt,
        scale,
        has_depth,
        conf.any(),
    )
    support = _screen_support(im, ic, feet, t, dt, scale, foot_w)
    rely_on_screen = bool(
        conf.any()
        and support.sum() > len(t) * 0.22
        and (uncertain or guess.sum() < 0.48 * support.sum())
    )
    stationary = _home_support(im, ic, foot_w, t, dt, conf) if rely_on_screen else None
    if stationary is not None:
        support, unit, roll = stationary
    projection = None
    if rely_on_screen:
        guess = support
        if stationary is None and has_depth and focal_px is None:
            projection = _screen_projection(track, t, p, im, ic, legs, conf)
    if projection is not None:
        image, focal, gain, ground, roll = projection
        p *= gain
        body, arms, legs, feet, foot_w = _bones(p, wc, dt)
        scale *= gain
        # A plant cannot span a missing interval if the reconstructed marker
        # reappears more than roughly a foot length from its last position.
        for a, b in _runs(conf == 0):
            if a > 0 and b < len(t):
                moved = np.linalg.norm(ground[b] - ground[a - 1], axis=1) > 0.25 * scale
                bridged = support[a - 1 : b + 1].all(axis=0)
                support[a:b, moved & bridged] = False
    # First solve permits arbitrary contact heights, so camera pitch can be
    # estimated from the stationary samples without assuming a horizontal floor.
    coarse = _trajectory(t, image, conf, feet, guess, foot_w, scale, has_depth, False)
    if projection is not None:
        rot, _ = _floor(ground, foot_w, t, scale, guess, roll)
        offset = _quantile(
            np.sum((coarse[:, None] + feet) * rot[1], axis=2), foot_w**2 * guess
        )
    elif guess.sum() >= 4:
        rot, offset = _floor(feet + coarse[:, None], foot_w, t, scale, guess)
    if stabilize and not has_depth:
        image[:, 2] = coarse[:, 2]
    cam = level(image, rot, offset)
    gait = None
    if projection is not None:
        gait = _gait_path(t, cam, im, ic, feet, foot_w, scale, support, conf)
        if gait is not None:
            support = gait[0]
    if stationary is not None:
        cam, rot = _static_camera(im, unit, roll, feet, guess, t, conf)
        offset = float(np.median(np.einsum("ti,i->t", image - cam @ rot, rot[1])))
    local = feet @ rot.T
    mask = _contacts(
        level(coarse[:, None] + feet, rot, offset), foot_w, t, dt, scale, True
    )
    if rely_on_screen:
        mask = support
    if stabilize:
        root = _trajectory(
            t,
            cam,
            conf,
            local,
            mask,
            foot_w,
            scale,
            has_depth,
            True,
            optical=projection is not None,
        )
        # Noisy relative foot depths can shrink the recovered path as the
        # planted markers dominate the root solve. Restore only the slow,
        # camera-supported depth trend, before projecting feet to their anchors.
        if (
            stationary is None
            and projection is None
            and rely_on_screen
            and has_depth
            and len(t) > 4
        ):
            shift = cam[:, 2:3] - root[:, 2:3]
            drift = _smooth(shift, conf, t, 0.62, 0.16 * scale)
            root[:, 2] += np.clip(drift[:, 0] - drift[0, 0], -2.4 * scale, 2.4 * scale)
    else:
        root = cam
    root[:, [0, 2]] -= root[0, [0, 2]]
    body = {k: v @ rot.T for k, v in body.items()}
    arms = [(a, b, h @ rot.T) for a, b, h in arms]
    legs = [leg.rotate(rot) for leg in legs]
    joints = _kinematics(
        t, dt, root, body, arms, legs, p @ rot.T, mask, foot_w, stabilize, scale
    )
    contacts = mask.reshape(len(t), 2, 2).any(axis=2)
    markers = [s + j for s in _SIDES for j in ("Heel", "Toe")]
    diagnostics = {
        "frames": len(t),
        "stabilized": bool(stabilize),
        "missing_world_frames": int((wc.max(axis=1) <= 0.035).sum()),
        "usable_image_frames": int((conf > 0).sum()),
        "unobserved_landmarks": [j for j in _LANDMARKS if not np.any(wc[:, j] > 0.035)],
        "camera_model": (
            "perspective"
            if has_depth
            else "weak_perspective"
            if conf.any()
            else "world_only"
        ),
        "focal_px": focal,
        "uncertain_camera": bool(
            uncertain or projection is not None or stationary is not None
        ),
        "stationary_projection": stationary is not None,
        "screen_scale": gain if projection is not None else None,
        "focal_prior_used": projection is not None,
        "cadence_hz": gait[1] if gait else None,
        "periodic_support": gait[2] if gait else None,
        "contact_evidence": "cadence"
        if gait
        else "stationary"
        if stationary is not None
        else "image"
        if rely_on_screen
        else "world",
        "ground_normal_camera": rot[1].tolist(),
        "ground_offset_m": offset,
        "root_displacement_m": (joints["Hips"][-1] - joints["Hips"][0]).tolist(),
        "contact_intervals": {
            name: [[int(a), int(b)] for a, b in _runs(mask[:, j])]
            for j, name in enumerate(markers)
        },
        "leg_lengths_m": {side: list(legs[i].lengths) for i, side in enumerate(_SIDES)},
    }
    return {
        "t": t,
        "joints": joints,
        "contacts": contacts,
        "fps": fps,
        "diagnostics": diagnostics,
    }
