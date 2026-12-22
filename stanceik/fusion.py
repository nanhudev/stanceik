"""Optional two-view assistance for hip-relative MediaPipe Pose tracks."""

from __future__ import annotations

import copy
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from scipy.ndimage import gaussian_filter1d, median_filter
from scipy.optimize import least_squares
from scipy.spatial.transform import Rotation


# No face/hand clusters in the rig fit: their repeated, correlated observations
# would give the head and wrists more influence than the rest of the body.
_BODY = np.array([0, 11, 12, 13, 14, 15, 16, 23, 24, 25, 26, 27, 28, 31, 32])
_TORSO = np.array([11, 12, 23, 24])
_BONES = np.array(
    [
        (11, 12),
        (23, 24),
        (11, 23),
        (12, 24),
        (11, 13),
        (12, 14),
        (13, 15),
        (14, 16),
        (23, 25),
        (24, 26),
        (25, 27),
        (26, 28),
        (27, 31),
        (28, 32),
        (29, 31),
        (30, 32),
    ]
)


def load_calibration(path, primary="1", secondary="2", *, translation_scale=0.001):
    """Read camera *names* from a FreeMoCap/Anipose TOML. Default input units are mm."""
    import tomllib

    with Path(path).open("rb") as stream:
        sections = tomllib.load(stream)
    cameras = {
        str(v["name"]): v
        for v in sections.values()
        if isinstance(v, dict) and "name" in v
    }
    if str(primary) == str(secondary):
        raise ValueError("Select distinct cameras")

    def convert(name):
        row = cameras[str(name)]
        return dict(
            K=row["matrix"],
            R=Rotation.from_rotvec(row["rotation"]).as_matrix().tolist(),
            t=(np.asarray(row["translation"]) * translation_scale).tolist(),
            size=row["size"],
            D=row.get("distortions", []),
            fisheye=row.get("fisheye", False),
        )

    return {"primary": convert(primary), "secondary": convert(secondary)}


def _norm(x):
    return np.linalg.norm(x, axis=-1)


def _unit(x):
    return x / np.maximum(1e-12, _norm(x))[..., None]


def _dot(x, y):
    return np.sum(x * y, axis=-1)


def _apply(R, x):
    return np.einsum("ij,...j->...i", R, x)


def _brown(x, coeff):
    k1, k2, p1, p2, k3 = coeff
    a, b = np.moveaxis(x, -1, 0)
    r2 = _dot(x, x)
    radial = 1 + r2 * (k1 + r2 * (k2 + r2 * k3))
    delta = np.stack(
        (
            2 * p1 * a * b + p2 * (r2 + 2 * a * a),
            p1 * (r2 + 2 * b * b) + 2 * p2 * a * b,
        ),
        -1,
    )
    return radial[..., None], delta


def _fish(theta, d):
    k1, k2, k3, k4 = d
    s = theta**2
    radius = theta * (1 + s * (k1 + s * (k2 + s * (k3 + s * k4))))
    derivative = 1 + s * (3 * k1 + s * (5 * k2 + s * (7 * k3 + s * 9 * k4)))
    return radius, derivative


@dataclass(frozen=True)
class _Camera:
    f: np.ndarray
    center: np.ndarray
    R: np.ndarray
    t: np.ndarray
    D: np.ndarray
    fisheye: bool

    @classmethod
    def parse(cls, values, track):
        size = np.array(values.get("size", [track["width"], track["height"]]), float)
        K = np.asarray(values["K"], float)
        R = np.asarray(values.get("R", np.eye(3)), float)
        t = np.asarray(values.get("t", [0, 0, 0]), float)
        if R.shape == (3,):
            R = Rotation.from_rotvec(R).as_matrix()
        fish = bool(values.get("fisheye", False))
        D = np.asarray(values.get("D", []), float).ravel()
        if (
            K.shape != (3, 3)
            or R.shape != (3, 3)
            or t.shape != (3,)
            or size.shape != (2,)
            or min(size) <= 0
            or not all(np.isfinite(x).all() for x in (size, K, R, t, D))
            or not np.allclose(R.T @ R, np.eye(3), atol=1e-5)
            or np.linalg.det(R) < 0
            or not np.allclose(K[2], [0, 0, 1])
            or K[0, 1]
            or K[1, 0]
            or min(K[0, 0], K[1, 1]) <= 0
            or len(D) not in ((0, 4) if fish else (0, 4, 5))
        ):
            raise ValueError(
                "Expected zero-skew K, proper R, metric t, and 4 fisheye or 4/5 Brown coefficients"
            )
        return cls(
            K.diagonal()[:2] / size,
            K[:2, 2] / size,
            R,
            t,
            np.pad(D, (0, (4 if fish else 5) - len(D))),
            fish,
        )

    def rays(self, uv, zoom=1.0):
        x = (uv - self.center) / (self.f * zoom)
        if self.fisheye:
            r = _norm(x)
            theta = np.minimum(r, 1.55)
            for _ in range(7):
                rd, slope = _fish(theta, self.D)
                theta = (theta - (rd - r) / np.maximum(slope, 1e-5)).clip(0, 1.569)
            rd, slope = _fish(theta, self.D)
            good = (abs(rd - r) < 1e-6) & (slope > 0)
            x = x * (np.tan(theta) / np.maximum(r, 1e-12))[..., None]
        else:
            reference = x
            if self.D.any():
                for _ in range(10):
                    radial, delta = _brown(x, self.D)
                    x = ((reference - delta) / np.maximum(radial, 1e-6)).clip(-5, 5)
            radial, delta = _brown(x, self.D)
            good = _norm(reference - (x * radial + delta)) < 1e-5
        ray = _unit(np.concatenate([x, np.ones_like(x[..., :1])], -1))
        return ray, good

    def project(self, points):
        xy = (points[..., :2] / np.maximum(points[..., 2:3], 1e-6)).clip(-20, 20)
        if self.fisheye:
            r = _norm(xy)
            rd, _ = _fish(np.arctan(r), self.D)
            xy = xy * (rd / np.maximum(r, 1e-12))[..., None]
        else:
            radial, delta = _brown(xy, self.D)
            xy = xy * radial + delta
        return xy * self.f + self.center


def _read(track):
    fps = float(track["fps"])
    dims = (fps, float(track["width"]), float(track["height"]))
    if not np.isfinite(dims).all() or min(dims) <= 0:
        raise ValueError("Expected positive fps and dimensions")
    frames = track["frames"]
    t = np.array([float(f.get("t", i / fps)) for i, f in enumerate(frames)])
    if not np.isfinite(t).all() or np.any(np.diff(t) <= 0):
        raise ValueError("Expected strictly increasing timestamps")
    arrays = []
    for field in ("image", "world"):
        a = np.zeros((len(t), 33, 4))
        for i, fr in enumerate(frames):
            raw = fr.get(field)
            if raw is None or len(raw) == 0:
                continue
            x = np.asarray(raw, float)
            if x.shape != (33, 4):
                raise ValueError(f"Expected 33x4 {field} or [] at frame {i}")
            a[i] = x
        a[~np.isfinite(a).all(axis=2)] = 0
        a[..., 3] = a[..., 3].clip(0, 1)
        if field == "image":
            a[..., 3] *= ((a[..., :2] >= 0) & (a[..., :2] <= 1)).all(-1)
        else:
            a[..., :3] -= a[:, 23:25, :3].mean(axis=1, keepdims=True)
        arrays.append(a)
    return t, *arrays


def _sync(times, query, data, dt, max_gap_s):
    """Linear interpolation strictly between nearby observations, never extrapolate."""
    index = np.searchsorted(times, query)
    lo, hi = np.maximum(index - 1, 0), np.minimum(index, len(times) - 1)
    left, right = np.abs(query - times[lo]) < 1e-7, np.abs(query - times[hi]) < 1e-7
    lo = np.where(right, hi, lo)
    hi = np.where(left, lo, hi)
    gap = times[hi] - times[lo]
    inside = (
        (query >= times[0] - 1e-7)
        & (query <= times[-1] + 1e-7)
        & (gap <= min(max_gap_s, dt * 1.65) + 1e-8)
    )
    frac = ((query - times[lo]) / np.maximum(gap, 1e-7)).clip(0, 1)[:, None, None]
    result = []
    for a in data:
        blend = a[lo] * (1 - frac) + a[hi] * frac
        blend[..., 3] = np.minimum(a[lo, :, 3], a[hi, :, 3]) * inside[:, None]
        result.append(blend)
    return inside, *result


def _rays(a, b, center):
    # Unit bearings in primary axes. Signed closest approach, distances along
    # the two rays and an angular residual comparable across resolutions.
    normal = np.cross(a, b)
    sin2 = np.maximum(_dot(normal, normal), 1e-12)
    da = _dot(np.cross(center, b), normal) / sin2
    db = _dot(np.cross(center, a), normal) / sin2
    separation = _dot(normal, center) / np.sqrt(sin2)
    angular = separation / np.maximum(1e-6, np.hypot(da, db))
    return da, db, separation, angular, np.sqrt(sin2)


def _refine(a, uv, confidence, camera, R, center, enable):
    # Optimize only the assistant camera. Preserve primary axes, principal points,
    # lens model and baseline length. Half the time blocks are kept for validation.
    valid = np.zeros_like(confidence, bool)
    valid[:, _BODY] = confidence[:, _BODY] >= 0.68
    frame, joint = np.nonzero(valid)
    report = {"accepted": False, "matches": len(frame)}
    if not enable or len(frame) < 120 or len(np.unique(frame)) < 16:
        return R, center, 1.0, report
    blocks = (frame // 7) % 2

    def subset(label):
        rows = np.flatnonzero(blocks == label)
        return rows[np.linspace(0, len(rows) - 1, min(1200, len(rows)), dtype=int)]

    train, test = subset(0), subset(1)
    if min(len(train), len(test)) < 40:
        return R, center, 1.0, report
    x, y = a[frame, joint], uv[frame, joint]

    def rig(param):
        rot = Rotation.from_rotvec(param[:3]).as_matrix() @ R
        C = Rotation.from_rotvec(param[3:6]).apply(center)
        return rot, C, np.exp(param[6])

    def residual(param, ids):
        rot, C, zoom = rig(param)
        b, ok = camera.rays(y[ids], zoom)
        da, db, _, angle, sine = _rays(x[ids], _apply(rot.T, b), C)
        good = ok & (da > 0) & (db > 0) & (sine > 0.08)
        return np.where(good, angle, 0.1)

    zero = np.zeros(7)
    initial = np.median(np.abs(residual(zero, test)))
    report["validation_before_mrad"] = float(initial * 1000)
    if not 0.004 < initial < 0.065:
        return R, center, 1.0, report

    def objective(param):
        r = residual(param, train) / 0.009
        # Smooth L1 with a Gaussian prior on rig and focal drift.
        prior = param / np.array([0.075] * 6 + [0.12])
        return np.r_[r / np.power(1 + r * r, 0.25) / np.sqrt(len(r)), prior]

    limit = np.array([0.065] * 6 + [0.10])
    xfit = least_squares(objective, zero, bounds=(-limit, limit), max_nfev=18).x
    final = np.median(np.abs(residual(xfit, test)))
    report["validation_after_mrad"] = float(final * 1000)
    if final > 0.8 * initial or final > 0.022:
        return R, center, 1.0, report
    rot, C, zoom = rig(xfit)
    report.update(
        accepted=True,
        rotation_deg=float(np.degrees(_norm(xfit[:3]))),
        baseline_turn_deg=float(np.degrees(_norm(xfit[3:6]))),
        focal_ratio=float(zoom),
    )
    return rot, C, zoom, report


def _interpolate(x, good, t):
    """Time interpolation plus distance to the nearest measured sample."""
    if not good.any():
        return np.zeros_like(x), np.full(len(t), np.inf)
    times = t[good]
    indices = np.searchsorted(times, t)
    near = np.minimum(
        abs(t - times[np.maximum(indices - 1, 0)]),
        abs(t - times[np.minimum(indices, len(times) - 1)]),
    )
    return np.column_stack([np.interp(t, times, v[good]) for v in x.T]), near


def _outliers(x, valid, t, dt):
    # An occluder can lie on the correct epipolar line. Check time and limb
    # consistency as independent tests, before learning either view's scale.
    innovation = np.zeros_like(valid, float)
    for j in range(33):
        fill, _ = _interpolate(x[:, j], valid[:, j], t)
        innovation[:, j] = _norm(fill - median_filter(fill, (5, 1), mode="nearest"))
    reject = innovation > max(0.12, 4 * dt)
    for a, b in _BONES:
        keep = valid[:, a] & valid[:, b] & ~reject[:, a] & ~reject[:, b]
        if keep.sum() < 6:
            continue
        d = _norm(x[:, a] - x[:, b])
        typical = np.median(d[keep])
        mad = np.median(abs(d[keep] - typical))
        wrong = keep & (abs(d - typical) > max(0.085, 0.36 * typical, 5.5 * mad))
        # Don't reject a reliable upstream joint for an errant wrist or toe.
        first = innovation[:, a] > innovation[:, b] + 0.035
        reject[:, a] |= wrong & first
        reject[:, b] |= wrong & ~first
    return reject


def _consistent_motion(a, b, center, confidence, t, dt, report):
    # Corresponding bearings sweep the same planes about the baseline. Compare
    # signed changes, so static calibration bias cancels. Weak motion is inconclusive.
    lag = max(1, round(0.25 / dt))
    if len(t) <= lag:
        return True
    axis = _unit(center)

    def change(rays):
        n = np.cross(axis, rays[:, _BODY])
        u, v = n[:-lag], n[lag:]
        angle = np.arctan2(_dot(np.cross(u, v), axis), _dot(u, v))
        return angle.clip(-0.18, 0.18), np.minimum(_norm(u), _norm(v)) > 0.18

    u, ok_a = change(a)
    v, ok_b = change(b)
    good = confidence[:, _BODY] > 0.6
    mask = (
        good[:-lag] & good[lag:] & ok_a & ok_b & ((t[lag:] - t[:-lag])[:, None] < 0.45)
    )
    if mask.sum() < 160:
        return True
    u, v = u[mask], v[mask]
    energy = np.mean(u * u + v * v)
    if energy < 2 * 0.018**2:
        return True
    agreement = float(2 * np.mean(u * v) / energy)
    report["motion_agreement"] = agreement
    return agreement >= 0.25


def _stereo(a, b, center, ca, cb, t, dt, report):
    da, db, sep, error, sine = _rays(a, b, center)
    pair = (ca >= 0.22) & (cb >= 0.22)
    geometry = pair & (da > 0) & (db > 0) & (sine > 0.09)
    robust = (geometry & (np.minimum(ca, cb) >= 0.5))[:, _BODY]
    report["matched_points"] = int(pair.sum())
    if not robust.any():
        return None
    angle = np.abs(error[:, _BODY][robust])
    distance = np.abs(sep[:, _BODY][robust])
    cutoff = float(np.clip(4.5 * np.median(angle), 0.012, 0.05))
    gap = float(np.clip(4.5 * np.median(distance), 0.065, 0.18))
    report.update(
        ray_gap_median_cm=float(100 * np.median(distance)),
        angular_median_mrad=float(1000 * np.median(angle)),
        min_parallax_deg=float(np.degrees(np.arcsin(0.09))),
    )
    if np.median(angle) > 0.037 or np.median(distance) > 0.16:
        return None
    valid = geometry & (abs(error) < cutoff) & (abs(sep) < gap)
    # The transverse variance of a ray grows with distance squared.
    fraction = (cb * da) ** 2 / np.maximum((ca * db) ** 2 + (cb * da) ** 2, 1e-12)
    x = a * da[..., None] + fraction[..., None] * (
        center + b * db[..., None] - a * da[..., None]
    )
    reject = _outliers(x, valid, t, dt)
    report.update(
        rejected_geometry=int((pair & ~valid).sum()),
        rejected_motion_or_length=int((valid & reject).sum()),
    )
    valid &= ~reject
    x[~valid] = 0
    q = (
        np.minimum(ca, cb)
        * np.minimum(1.0, sine / 0.32)
        / (1 + (error / cutoff) ** 2 + (sep / gap) ** 2) ** 0.5
    )
    return x, np.where(valid, q, 0.0)


def _align(world, reference, confidence, max_turn=0.55):
    # Robust, clip-wide similarity of hip-relative vectors, without translation.
    # This corrects scale and off-axis bias of monocular worlds, not the stereo result.
    hips = world[:, 23:25, 3].min(axis=1)
    weights = np.minimum(world[:, _BODY, 3], confidence[:, _BODY]) * hips[:, None]
    keep = weights > 0.36
    src = world[:, _BODY, :3][keep]
    dst = reference[:, _BODY][keep]
    rot, gain = np.eye(3), 1.0
    if len(src) >= 20 and np.mean(_norm(src)) > 0.04:
        prior = weights[keep] ** 2 / (0.08 + _dot(src, src))
        w = prior.copy()
        for _ in range(5):
            cov = np.einsum("ti,tj,t->ij", dst, src, w)
            u, _, vt = np.linalg.svd(cov + np.eye(3) * 1e-5 * w.sum())
            r = u @ np.diag([1.0, 1.0, np.linalg.det(u @ vt)]) @ vt
            v = Rotation.from_matrix(r).as_rotvec()
            rot = Rotation.from_rotvec(
                v * min(1.0, max_turn / max(1e-9, _norm(v)))
            ).as_matrix()
            pred = _apply(rot, src)
            ratio = (w * _dot(pred, dst)).sum() / max(
                1e-9, (w * _dot(pred, pred)).sum()
            )
            gain = float(np.clip(ratio, 0.65, 1.6))
            w = prior / (1 + (_norm(pred * gain - dst) / 0.095) ** 2)
    return _apply(rot, world[..., :3]) * gain, gain


def _correct(estimate, target, weights, dt):
    # A nearby good pair constrains the per-marker bias of the 1-view fallback.
    # Normalized convolution fades to the aligned monocular pose across long gaps.
    diff = target - estimate
    w = weights**2 / (1 + (_norm(diff) / 0.22) ** 2)
    sigma = min(30.0, max(0.6, 0.16 / dt))
    mass = gaussian_filter1d(w, sigma, axis=0, mode="constant")
    offset = gaussian_filter1d(diff * w[..., None], sigma, axis=0, mode="constant")
    return estimate + offset / (mass[..., None] + 0.018)


def _along(point, ray, center=0.0):
    return center + _dot(point - center, ray)[..., None] * ray


def _depth_branches(index, candidates, observed, known, t, length):
    # Two intersections per ray. A framewise nearest choice can alternate
    # between the front and back of a bone sphere. Minimize the whole run's
    # cost, including motion relative to its parent and measured boundaries.
    sigma = max(0.055, 0.24 * length)
    unary = np.sum((candidates - observed[index, None]) ** 2, axis=-1) / sigma**2

    def velocity(i):
        return 0.018 + 1.15 * (t[i] - t[i - 1])

    chosen = np.zeros(len(index), int)
    cuts = np.flatnonzero(np.diff(index) > 1) + 1
    for run in np.split(np.arange(len(index)), cuts):
        start, end = index[run[0]], index[run[-1]]
        cost = unary[run[0]].copy()
        if start > 0 and known[start - 1]:
            cost += (
                _norm(candidates[run[0]] - observed[start - 1]) / velocity(start)
            ) ** 2
        links = []
        for j in run[1:]:
            diff = candidates[j - 1, :, None] - candidates[j, None]
            options = cost[:, None] + np.sum(diff**2, axis=-1) / velocity(index[j]) ** 2
            links.append(np.argmin(options, axis=0))
            cost = unary[j] + options.min(axis=0)
        if end + 1 < len(t) and known[end + 1]:
            cost += (
                _norm(candidates[run[-1]] - observed[end + 1]) / velocity(end + 1)
            ) ** 2
        chosen[run[-1]] = np.argmin(cost)
        for j, link in zip(run[-2::-1], reversed(links), strict=True):
            chosen[j] = link[chosen[j + 1]]
    return chosen


def _limb_depth(
    relative, result, stereo, supported, from_b, a, b, origin, center, weight, t
):
    # Intersect a single visible ray with the parent-centred bone sphere. Blend
    # the nearer depth solution only for a stable segment with a supported parent.
    points = origin + result
    for parent, child in _BONES[4:]:
        measured = (weight[:, parent] > 0.48) & (weight[:, child] > 0.48)
        need = (
            ~stereo[:, child]
            & supported[:, child]
            & (stereo[:, parent] | supported[:, parent])
        )
        if measured.sum() < 10 or not need.any():
            continue
        samples = _norm(relative[measured, child] - relative[measured, parent])
        length = np.median(samples)
        mad = np.median(abs(samples - length))
        if length < 0.06 or mad > 0.13 * length:
            continue
        ray = np.where(from_b[need, child, None], b[need, child], a[need, child])
        start = from_b[need, child, None] * center
        base = points[need, parent]
        closest = _along(base, ray, start)
        lateral = _norm(closest - base)
        half = np.sqrt(np.maximum(0.0, length**2 - lateral**2))
        guess = _dot(points[need, child] - closest, ray)
        # Downweight tangencies and rays which miss the sphere.
        w = 0.84 / (
            1
            + (mad / (0.08 * length)) ** 2
            + (np.maximum(0.0, lateral - length) / 0.04) ** 2
        )
        options = np.stack([-half, half], axis=1)
        vectors = (closest - base)[:, None, :] + options[..., None] * ray[:, None, :]
        choice = _depth_branches(
            np.flatnonzero(need),
            vectors,
            points[:, child] - points[:, parent],
            measured,
            t,
            length,
        )
        delta = np.clip(options[np.arange(len(guess)), choice] - guess, -0.26, 0.26)
        points[need, child] += (w * delta)[:, None] * ray
    return points - origin


def _bridge(x, stereo, use_b, points, b, center, t, ca, cb, uv, camera):
    # Across short holes the assistant observes curvature of the trajectory
    # transverse to its rays. Anchor the endpoints in both views so a static
    # calibration offset does not become a jump in the reconstructed pixels.
    index = np.arange(len(t))[:, None]
    good = stereo & (ca >= 0.5) & (cb >= 0.5)
    left = np.maximum.accumulate(np.where(good, index, -1), axis=0)
    right = np.minimum.accumulate(np.where(good, index, len(t))[::-1], axis=0)[::-1]
    i, j = np.nonzero(use_b & (left >= 0) & (right < len(t)))
    lo, hi = left[i, j], right[i, j]
    span = t[hi] - t[lo]
    keep = (span > 0) & (span < 0.62)
    i, j, lo, hi, span = (v[keep] for v in (i, j, lo, hi, span))
    bias = np.zeros_like(uv)
    if not len(i):
        return bias
    alpha = ((t[i] - t[lo]) / span)[:, None]

    def lerp(values):
        return values[lo, j] * (1 - alpha) + values[hi, j] * alpha

    linear = lerp(x)
    depth = _norm(linear - center)
    direction = b[i, j]
    transverse = (direction - _unit(lerp(b))) * depth[:, None]
    # Suppress pixel noise on static holds. For large innovations restore
    # transverse motion and some depth from the aligned monocular estimate.
    motion = _norm(transverse) ** 2
    trust = motion / (motion + 0.042**2)
    along = _dot(points[i, j] - linear, direction)
    prediction = linear + trust[:, None] * (
        transverse + (0.45 * along)[:, None] * direction
    )
    fade = np.clip((0.62 - span) / 0.22, 0.0, 1.0)[:, None]
    points[i, j] += fade * (prediction - points[i, j])
    bias[i, j] = fade * (lerp(uv) - camera.project(linear))
    return bias


def _recover(x, q, a, b, ca, cb, wa, wb, center, t, dt, report, uv, camera):
    hips = q[:, 23:25].min(axis=1)
    anchor = hips > 0.24
    if not anchor.any():
        return None
    # Estimate absolute depth only to reproject hidden primary markers. For short
    # occlusions correct the interpolated position perpendicular to the good ray.
    root, age = _interpolate(x[:, 23:25].mean(axis=1), anchor, t)
    ha, hb = ca[:, 23:25].min(axis=1), cb[:, 23:25].min(axis=1)
    ra, rb = _unit(a[:, 23:25].mean(1)), _unit(b[:, 23:25].mean(1))
    use_a = (~anchor) & (ha >= hb) & (ha > 0.4)
    use_b = (~anchor) & (hb > ha) & (hb > 0.4)
    root[use_a] = _along(root[use_a], ra[use_a])
    root[use_b] = _along(root[use_b], rb[use_b], center)
    origin = root[:, None]
    relative = x - origin
    weight = np.minimum(hips[:, None], q)
    pa, sa = _align(wa, relative, weight)
    pb, sb = _align(wb, relative, weight)
    report.update(
        primary_world_scale=sa,
        secondary_world_scale=sb,
        stereo_pelvis_frames=int(anchor.sum()),
    )
    wa_conf = np.minimum(wa[..., 3], wa[:, 23:25, 3].min(1)[:, None])
    wb_conf = np.minimum(wb[..., 3], wb[:, 23:25, 3].min(1)[:, None])
    pa = _correct(pa, relative, np.minimum(weight, wa_conf), dt)
    pb = _correct(pb, relative, np.minimum(weight, wb_conf), dt)

    # When rays conflict, compare them to a temporally independent prediction.
    # A single ray can update transverse motion but cannot measure its own depth.
    prior = np.zeros_like(relative)
    when = np.zeros_like(q)
    for j in range(33):
        prior[:, j], when[:, j] = _interpolate(relative[:, j], weight[:, j] > 0.32, t)
    expected = origin + prior
    da = _norm(np.cross(expected, a))
    db = _norm(np.cross(expected - center, b))
    trust = np.exp(-when / 0.14)
    score_a = ca / (1 + trust * (da / 0.10) ** 2)
    score_b = cb / (1 + trust * (db / 0.10) ** 2)
    from_b = (score_b > score_a * 1.08) & (cb > 0.28)
    chosen = np.where(from_b[..., None], pb, pa)
    conf = np.where(from_b, wb_conf, wa_conf)
    along = (
        np.where(
            from_b[..., None],
            _along(chosen + origin, b, center),
            _along(chosen + origin, a),
        )
        - origin
    )
    # Cross-fade the missing depth toward nearby measured depth. The ray still
    # carries high-frequency image motion through the gap.
    old = (
        np.where(from_b[..., None], _along(expected, b, center), _along(expected, a))
        - origin
    )
    mix = np.where(conf > 0.2, 0.65 * trust, 1.0)
    single = along + (old - along) * mix[..., None]
    geometric = (age[:, None] <= 0.38) & ((conf > 0.2) | (when < 0.22))
    single = np.where(geometric[..., None], single, chosen)

    stereo = (q > 0.15) & (age[:, None] <= 0.38)
    best = np.where(from_b, cb, ca)
    supported = (best > 0.28) & ((conf > 0.2) | (geometric & (when < 0.22)))
    # Reduce confidence for a single-view depth prior or a large unconfirmed
    # innovation. Never convert a purely interpolated point to an observation.
    distance = np.where(from_b, db, da)
    conflict = np.minimum(ca, cb) >= 0.45
    mono_conf = (
        best
        * np.where(from_b, 0.78, 1.0)
        / (1 + conflict * trust * (distance / 0.23) ** 2)
    )
    mono_conf = np.minimum(mono_conf, np.where(conf > 0.2, conf, 0.53))
    strength = np.maximum(ca, cb) * (0.70 + 0.30 * q)
    confidence = np.where(stereo, strength, np.where(supported, mono_conf, 0.0))
    result = np.where(stereo[..., None], relative, single)
    # For a point without ray support retain the primary world measurement (if any).
    unobserved = ~(supported | stereo)
    result[unobserved] = pa[unobserved]
    confidence[unobserved] = np.minimum(wa_conf[unobserved], 0.35)
    result = _limb_depth(
        relative,
        result,
        stereo,
        supported & geometric,
        from_b,
        a,
        b,
        origin,
        center,
        weight,
        t,
    )
    points = result + origin
    bias = _bridge(
        x,
        stereo,
        ~stereo & from_b & supported & geometric,
        points,
        b,
        center,
        t,
        ca,
        cb,
        uv,
        camera,
    )
    origin = points[:, 23:25].mean(1, keepdims=True)
    result = points - origin
    projected = (
        (from_b & supported & ~stereo) | (stereo & (ca < 0.5) & (cb > ca))
    ) & geometric
    report.update(
        stereo_points=int(stereo.sum()),
        secondary_only_points=int((~stereo & from_b & supported).sum()),
        primary_only_points=int((~stereo & ~from_b & supported).sum()),
        unsupported_points=int(unobserved.sum()),
    )
    return result, confidence, projected, origin, bias


def _orientation_fill(out, report, wa, wb, dt):
    # Optional uncalibrated mode: absolute translation and image reprojection
    # are unobservable. Only fill missing local 3D markers, never primary pixels.
    pair = np.minimum(wa[..., 3], wb[..., 3])
    pair = np.minimum(pair, pair[:, 23:25].min(1)[:, None])
    valid = pair[:, _BODY] >= 0.62
    rows = np.arange(len(wa))
    train = (rows // 7) % 2 == 0
    check = valid & ~train[:, None]
    if min(valid[train].sum(), check.sum()) < 70:
        report["reason"] = "insufficient_world_overlap"
        return out, report
    pose, scale = _align(wb, wa[..., :3], pair * train[:, None], max_turn=np.pi)
    residual = _norm(pose - wa[..., :3])
    err = residual[:, _BODY][check]
    torso = (pair[:, _TORSO] > 0.6).all(1)
    spans = _norm(wa[torso, 11:13, :3].mean(1) - wa[torso, 23:25, :3].mean(1))
    width = _norm(wa[torso, 11, :3] - wa[torso, 12, :3])
    report["orientation_validation_mm"] = float(1000 * np.median(err))
    if (
        len(spans) < 10
        or np.median(width) < 0.08
        or np.median(err) > 0.30 * np.median(spans)
        or np.percentile(err, 90) > 0.63 * np.median(spans)
        or not 0.7 < scale < 1.5
    ):
        report["reason"] = "inconsistent_world_alignment"
        return out, report
    pose = _correct(pose, wa[..., :3], pair, dt)
    score = 0.70 * np.minimum(wb[..., 3], wb[:, 23:25, 3].min(1)[:, None])
    for j in range(33):
        test = (pair[:, j] > 0.6) & ~train
        cap = (
            0.45
            if test.sum() < 4
            else 0.80 / (1 + (np.median(residual[test, j]) / 0.24) ** 2)
        )
        score[:, j] = np.minimum(score[:, j], cap)
    missing = wa[..., 3] < 0.3
    # Use a consistent pair of hips if the original pelvis was lost.
    missing[:, 23:25] = missing[:, 23:25].any(1)[:, None]
    fill = missing & (score > 0.28)
    fill[:, 23:25] = fill[:, 23:25].all(1)[:, None]
    reliable_root = ((wa[:, 23:25, 3] >= 0.3) | fill[:, 23:25]).all(1)
    fill &= reliable_root[:, None]
    recovered = np.concatenate([pose, score[..., None]], -1)
    points = np.where(fill[..., None], recovered, wa)
    points[..., :3] -= points[:, 23:25, :3].mean(1, keepdims=True)
    for i in np.flatnonzero(fill.any(1)):
        out["frames"][i]["world"] = points[i].tolist()
    report.update(
        mode="orientation_only",
        secondary_world_scale=scale,
        reprojected_points=0,
        assisted_frames=int(fill.any(1).sum()),
        secondary_only_points=int(fill.sum()),
        recovered_frames=int(((wa[..., 3].max(1) == 0) & fill.any(1)).sum()),
    )
    return out, report


def fuse(
    primary: dict,
    secondary: dict | None,
    *,
    calibration=None,
    offset_s=0.0,
    refine=True,
    fit_orientation=False,
    max_gap_s=0.20,
):
    """Return (primary-format track, aggregate diagnostics). Inputs are never modified.

    calibration = {"primary": {"K": K1, "R": R1, "t": t1}, "secondary": {...}}.
    K in pixels, world-to-camera R (matrix or rotvec), t in metres. Optional size
    [width,height], D and fisheye. Positive offset samples secondary at primary t + offset_s.
    Without calibration the default is exact passthrough. fit_orientation=True
    opts in to validated, world-only filling. max_gap_s caps temporal interpolation.
    Coordinates stay X right, Y down, Z away in the primary camera, hip-relative.
    """
    offset_s = float(offset_s)
    if not np.isfinite(max_gap_s) or max_gap_s < 0:
        raise ValueError("Expected finite non-negative max_gap_s")
    if not np.isfinite(offset_s):
        raise ValueError("Expected finite offset_s")
    out = copy.deepcopy(primary)
    report = dict(mode="primary", frames=len(primary["frames"]), offset_s=offset_s)

    def fallback(reason):
        report["reason"] = reason
        return out, report

    if not primary["frames"] or not secondary or not secondary.get("frames"):
        return fallback("empty_view")
    if calibration is None and not fit_orientation:
        return fallback("no_calibration")
    t, ia, wa = _read(primary)
    s, ib, wb = _read(secondary)
    dt = float(np.median(np.diff(t))) if len(t) > 1 else 1 / primary["fps"]
    inside, ib, wb = _sync(
        s, t + offset_s, (ib, wb), 1 / float(secondary["fps"]), max_gap_s
    )
    report["overlap_frames"] = int(inside.sum())
    if not inside.any():
        return fallback("no_overlap")
    if calibration is None:
        return _orientation_fill(out, report, wa, wb, dt)
    f = _Camera.parse(calibration["primary"], primary)
    g = _Camera.parse(calibration["secondary"], secondary)
    R = g.R @ f.R.T
    center = f.t - R.T @ g.t
    if _norm(center) < 1e-5:
        return fallback("coincident_centers")
    a, ok = f.rays(ia[..., :2])
    ca = ia[..., 3] * ok
    R, center, zoom, info = _refine(
        a, ib[..., :2], np.minimum(ca, ib[..., 3]), g, R, center, refine
    )
    report["refinement"] = info
    b, ok = g.rays(ib[..., :2], zoom)
    cb = ib[..., 3] * ok
    b = _apply(R.T, b)
    wb[..., :3] = _apply(R.T, wb[..., :3])
    if not _consistent_motion(a, b, center, np.minimum(ca, cb), t, dt, report):
        return fallback("inconsistent_motion")
    both = _stereo(a, b, center, ca, cb, t, dt, report)
    if both is None:
        return fallback("unreliable_geometry")
    # Detect calibration in the wrong units or swapped rigs before applying
    # metre-scale priors. Compare measured long segments to the detector itself.
    x, q = both
    proximal, distal = _BONES[2:12].T
    measured = _norm(x[:, proximal] - x[:, distal])
    expected = _norm(wa[:, proximal, :3] - wa[:, distal, :3])
    stable = (
        (q[:, proximal] > 0.35)
        & (q[:, distal] > 0.35)
        & (expected > 0.06)
        & (wa[:, proximal, 3] > 0.5)
        & (wa[:, distal, 3] > 0.5)
    )
    if stable.any() and not 0.4 < np.median(measured[stable] / expected[stable]) < 2.5:
        return fallback("inconsistent_metric_scale")
    recovered = _recover(
        *both, a, b, ca, cb, wa, wb, center, t, dt, report, ia[..., :2], f
    )
    if recovered is None:
        return fallback("no_stereo_pelvis")
    xyz, wc, replace, origin, bias = recovered
    uv = f.project(xyz + origin) + bias
    replace &= (xyz[..., 2] + origin[..., 2] > 0) & ((uv >= 0) & (uv <= 1)).all(-1)
    # Preserve genuine primary pixels. Only impute a hidden or rejected observation.
    image = ia.copy()
    image[..., :2][replace] = uv[replace]
    image[..., 2][replace] = (xyz[..., 2] * f.f[0] / np.maximum(origin[..., 2], 0.05))[
        replace
    ]
    image[..., 3][replace] = np.minimum(wc[replace], 0.78)
    world = np.concatenate([xyz, wc[..., None]], -1)
    use = inside & (cb[:, _BODY].max(1) > 0.28) & (wc[:, 23:25].min(1) > 0.16)
    for i in np.flatnonzero(use):
        row = out["frames"][i]
        row["world"] = world[i].tolist()
        if image[i, :, 3].any():
            row["image"] = image[i].tolist()
    report.update(
        mode="calibrated",
        assisted_frames=int(use.sum()),
        fallback_frames=int((~use).sum()),
        reprojected_points=int(replace[use].sum()),
        recovered_frames=int((use & (wa[..., 3].max(1) == 0)).sum()),
        recovered_image_frames=int(
            (use & (ia[..., 3].max(1) == 0) & replace.any(1)).sum()
        ),
    )
    return out, report
