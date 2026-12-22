"""Optional grayscale, two-frame recovery for fixed-pitch ground odometry.

Input geometry exposes the Ground projection from stanceik. The estimator only
needs two consecutive images, their tracked 2-D subjects and the first-pass
ground measurements. All displacements are in camera-height units.
"""

from __future__ import annotations

from dataclasses import dataclass
import cv2
import numpy as np
from scipy import fft
from scipy.ndimage import gaussian_filter1d


from .floorflow import Ground, rotate


def visible_subject(frame, g):
    if not frame["image"]:
        return None
    sample = np.asarray(frame["image"], float)
    points = sample[(sample[:, 3] > 0.25) & np.isfinite(sample).all(1), :2]
    if len(points) < 4:
        return None
    xy = points * (g.width, g.height)
    pad = max(0.12 * np.ptp(xy[:, 1]), 0.035 * g.height)
    return xy.min(0) - pad, xy.max(0) + pad


def support_mask(uv, g, box):
    ok = (uv[..., 0] >= 1) & (uv[..., 0] < g.width - 2)
    ok &= (uv[..., 1] >= 1) & (uv[..., 1] < g.height - 2)
    if box is not None:
        lo, hi = box
        ok &= np.any((uv < lo) | (uv > hi), axis=-1)
    return ok


def range_hint(g, frames):
    # The subject range only centres a broad translation search. The final
    # motion is an unconstrained local SE(2) image registration.
    samples = []
    for f in frames:
        if not f["image"]:
            continue
        pts = np.asarray(f["image"])
        feet = pts[27:33]
        good = feet[feet[:, 3] > 0.5]
        if not len(good):
            continue
        v = good[:, 1].max() * g.height
        if v > g.horizon:
            samples.append([np.mean(pts[23:25, 0]) * g.width, v])
    if not samples:
        return np.zeros(2)
    return g.plane(np.median(samples, axis=0))


class FarRays:
    """Compare distant texture in azimuth coordinates, without a flow prior."""

    def __init__(self, g):
        self.g = g
        self.enabled = g.horizon > 8
        if not self.enabled:
            return
        # Uniform angular sampling of all rays above the inferred floor horizon.
        f = g.focal
        cos = 1.0 / np.hypot(1.0, g.tilt)
        sin = cos * g.tilt
        k = f / cos
        limit = np.arctan(0.5 * g.width / k)
        n = fft.next_fast_len(g.width, real=True)
        self.spacing = 2 * limit / (n - 1)
        lon = np.linspace(-limit, limit, n)[None, :]
        el_max = cos * g.horizon / (k + sin * g.horizon)
        el = np.linspace(0.0, el_max, min(48, int(g.horizon)))[:, None]
        den = np.cos(lon) - g.tilt * el
        u = g.width / 2 + k * np.sin(lon) / den
        v = g.horizon - k * el / cos / den
        self.xy = np.stack([u, v], axis=2).astype("f")
        self.shift = np.arange(-n // 2, n // 2 + 1)
        self.size = n

    def rays(self, gray, box):
        mask = support_mask(self.xy, self.g, box).astype("f")
        im = cv2.remap(
            gray, self.xy, None, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE
        ).astype("f")
        # Local band pass suppresses DC and slow exposure gradients.
        band = im - cv2.GaussianBlur(im, (0, 1), max(1.0, self.size / 230.0))
        scale = max(1.0, float(np.sqrt(np.mean((band * mask) ** 2))))
        band = (band / scale).clip(-3.0, 3.0) * mask
        return fft.rfft(np.stack([band, band**2, mask]), 2 * self.size, axis=2)

    def match(self, previous, current, box_a, box_b):
        if not self.enabled:
            return 0.0, 0.0, 0.0
        p = self.rays(previous, box_a)
        q = self.rays(current, box_b)
        cov = fft.irfft((p * q[[0, 2, 1]].conj()).sum(axis=1))[:, self.shift]
        scale = np.sqrt(np.maximum(1.0, cov[1] * cov[2]))
        score = cov[0] / scale
        idx = np.argmax(score)
        other = abs(self.shift - self.shift[idx]) > max(3, self.size * 0.01)
        margin = float(score[idx] - score[other].max())
        sub = 0.0
        if 0 < idx < len(score) - 1:
            lo, mid, hi = score[idx - 1 : idx + 2].astype(float)
            if 2 * mid > lo + hi:
                sub = 0.5 * (lo - hi) / (lo + hi - 2 * mid)
        return float((self.shift[idx] + sub) * self.spacing), float(score[idx]), margin


def sample(image, uv):
    """Bilinear scalar/vector sampling, with values outside handled by the mask."""
    return cv2.remap(
        image,
        uv.astype("f").reshape(-1, 1, 2),
        None,
        cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_REPLICATE,
    )[:, 0]


def gradients(gray, sigma):
    blurred = cv2.GaussianBlur(gray.astype("f"), (0, 0), sigma)
    x = cv2.Sobel(blurred, -1, 1, 0, scale=0.125)
    y = cv2.Sobel(blurred, -1, 0, 1, scale=0.125)
    return np.stack((blurred, x, y), axis=2)


class Surface:
    """One high-contrast sample per image cell, spread over visible floor rays."""

    def __init__(self, g, gray, box, valid=None):
        self.valid = valid
        self.box = box
        self.g = g
        self.levels = [gradients(gray, max(0.8, g.height * s)) for s in (0.006, 0.0013)]
        small = self.levels[-1]
        grad = np.hypot(small[:, :, 1], small[:, :, 2])
        # A tile controls sampling density only. No location is mandated.
        cell = max(6, round(np.sqrt(gray.size / 2400.0)))
        self.cell = cell
        h, w = gray.shape
        ny, nx = h // cell, w // cell
        view = grad[: ny * cell, : nx * cell].reshape(ny, cell, nx, cell)
        best = view.transpose(0, 2, 1, 3).reshape(ny, nx, -1).argmax(2)
        iy, ix = np.indices((ny, nx))
        u = ix * cell + best % cell
        v = iy * cell + best // cell
        points = np.stack([u, v], axis=2)
        keep = support_mask(points, g, box) & (v > g.horizon + 0.02 * g.height)
        strength = grad[v, u]
        keep &= strength >= max(1.5, 0.15 * np.percentile(strength, 90))
        # Include texture interiors for large motions. Restricting all samples
        # to edges is ambiguous between opposite contrast transitions.
        mid = np.stack((ix * cell + cell // 2, iy * cell + cell // 2), axis=-1)
        use = support_mask(mid, g, box) & (mid[..., 1] > g.horizon + 0.02 * g.height)
        use &= (ix + 2 * iy) % 4 != 0
        if valid is not None:
            keep &= valid[v, u]
            use &= valid[mid[..., 1], mid[..., 0]]
        self.sites = mid[use]
        self.uv = points[keep]
        self.xz = g.plane(self.uv)
        self.gray = [layer[v[keep], u[keep], 0] for layer in self.levels]
        self.test = (ix[keep] + 2 * iy[keep]) % 4 == 0
        self.fit = ~self.test
        self.weight = np.clip((v[keep] - g.horizon) / (g.height - g.horizon), 0.0, 1.0)

    def supports(self, xy):
        use = support_mask(xy, self.g, self.box)
        if self.valid is not None:
            u, v = np.rint(xy[use]).astype(int).T
            use[use] = self.valid[v, u]
        return use

    def directions(self):
        # A translation cannot rotate the distribution of ground texture
        # gradients. Transform covectors with the projection Jacobian.
        g = self.g
        u, v = self.uv[self.fit].T
        x, y = self.levels[-1][v, u, 1:].T
        right = x * g.focal * np.hypot(1.0, g.tilt)
        ahead = -x * (u - 0.5 * g.width) - y * (v - g.horizon)
        phi = np.arctan2(ahead, right) % np.pi
        weight = np.sqrt(np.hypot(x, y)) * self.weight[self.fit]
        h = np.histogram(phi, bins=180, range=(0.0, np.pi), weights=weight)[0]
        return gaussian_filter1d(h, 2.0, mode="wrap") - h.mean()


def texture_heading(A, B):
    x, y = A.directions(), B.directions()
    power = np.linalg.norm(x) * np.linalg.norm(y)
    if power < 1.0e-8:
        return 0.0, 0.0, 0.0
    limits = np.arange(-23, 24)
    corr = fft.irfft(fft.rfft(y) * fft.rfft(x).conj())[limits] / power
    peak = corr.argmax()
    if peak == 0 or peak == len(corr) - 1:
        return 0.0, 0.0, 0.0
    lo, mid, hi = corr[peak - 1 : peak + 2]
    sub = 0.5 * (hi - lo) / max(1.0e-9, 2 * mid - lo - hi)
    margin = mid - np.max(corr[abs(limits - limits[peak]) >= 5])
    return np.deg2rad(limits[peak] + sub), mid, margin


def coarse_offset(left, right, angle, origin, radius):
    # Coarse direct registration in the ground plane. Compare intensities
    # throughout the predicted overlap rather than choosing nearest features.
    g = left.g
    if len(left.sites) < 16:
        return None
    u, v = left.sites.T
    X = rotate(g.plane(left.sites) - origin, angle) + origin
    value = left.levels[0][v, u, 0]
    weight = ((v - g.horizon) / (g.height - g.horizon)).astype("f")
    samples = 23
    grid = np.linspace(-radius, radius, samples, dtype="f")
    shifts = np.stack(np.meshgrid(grid, grid), axis=-1).reshape(-1, 2)
    xz = X.astype("f")[None] + shifts[:, None]
    xy = g.image(xz).astype("f")
    mask = right.supports(xy)
    W = weight[None] * mask
    pred = cv2.remap(right.levels[0][:, :, 0], xy, None, cv2.INTER_LINEAR)
    d = np.minimum(abs(pred - value), 32.0)
    mass = W.sum(1)
    loss = (W * d).sum(1) / np.maximum(1.0, mass)
    loss += 4.0 * (shifts**2).sum(1) / (radius**2)
    loss[mass < max(12.0, 0.25 * weight.sum())] = np.inf
    if not np.any(np.isfinite(loss)):
        return None
    return shifts[loss.argmin()].astype(float)


def equations(A, B, angle, offset, origin, level, backward):
    g = A.g
    X = A.xz[A.fit] - origin
    s, c = np.sin(angle), np.cos(angle)
    if backward:
        r = rotate(X - offset, -angle)
        xz = r + origin
    else:
        r = rotate(X, angle)
        xz = r + origin + offset
    uv = g.image(xz)
    use = B.supports(uv)
    v, gx, gy = sample(B.levels[level], uv).T
    residual = v - A.gray[level][A.fit]
    inv = 1.0 / np.maximum(0.05, xz[:, 1] + g.tilt)
    dr = gx * inv * g.focal * np.hypot(1.0, g.tilt)
    df = -inv * (gx * (uv[:, 0] - g.width * 0.5) + gy * (uv[:, 1] - g.horizon))
    da = -dr * r[:, 1] + df * r[:, 0]
    if backward:
        J = np.column_stack([-da, -c * dr + s * df, -s * dr - c * df])
    else:
        J = np.column_stack([da, dr, df])
    w = use / (1.0 + (residual / (12.0 if level == 0 else 6.0)) ** 2)
    return np.einsum("ni,nj,n->ij", J, J, w), -np.einsum("ni,n->i", J, w * residual)


def refine(A, B, angle, offset, origin, coarse):
    schedule = [(0, 8), (1, 6)] if coarse else [(1, 5)]
    for level, n in schedule:
        for _ in range(n):
            lhs, rhs = equations(A, B, angle, offset, origin, level, False)
            l, r = equations(B, A, angle, offset, origin, level, True)
            mat = lhs + l
            if np.linalg.cond(mat) > 1.0e6:
                return None
            dx = np.linalg.solve(mat, rhs + r)
            offset = offset + dx[1:]
            angle += dx[0]
            if np.linalg.norm(dx) < 2.0e-5:
                break
    return float(angle), origin + offset - rotate(origin, angle)


def check(A, B, angle, shift):
    # Out-of-fit bidirectional contrast agreement at a second set of points.
    def residual(a, b, sign):
        X = a.xz[a.test]
        Y = rotate(X, angle) + shift if sign == 1 else rotate(X - shift, -angle)
        xy = a.g.image(Y)
        good = b.supports(xy)
        dst = sample(b.levels[-1], xy)
        err = abs(dst[:, 0] - a.gray[-1][a.test])
        return err[good]

    e = np.r_[residual(A, B, 1), residual(B, A, -1)]
    if len(e) < 24:
        return 0.0, np.inf, len(e)
    return float(np.mean(e < 12.0)), float(np.mean(np.minimum(e, 32.0))), len(e)


def ground_warp(g, angle, shift):
    # Convert the SE(2) fit to a plane homography for a fresh sparse check.
    t = g.tilt
    s = np.hypot(1.0, t)
    a = np.array(
        [
            [s, 0.0, -0.5 * g.width * s],
            [0.0, -t, g.focal * s * s + t * g.horizon],
            [0.0, 1.0, -g.horizon],
        ]
    )
    c, sn = np.cos(angle), np.sin(angle)
    motion = np.array([[c, -sn, shift[0]], [sn, c, shift[1]], [0.0, 0.0, 1.0]])
    return np.linalg.solve(a, motion @ a)


def verify(gray_a, gray_b, A, B, angle, shift):
    # Evaluate independent corner centres in unused sampling tiles. Align
    # the target image first so large perspective changes do not invalidate LK.
    h, w = gray_a.shape
    u, v = np.arange(w)[None, :], np.arange(h)[:, None]
    allow = ((u // A.cell + 2 * (v // A.cell)) % 4 == 0) & (v > A.g.horizon + 0.02 * h)
    if A.valid is not None:
        allow &= A.valid
    if A.box is not None:
        (x0, y0), (x1, y1) = A.box
        allow &= (u < x0) | (u > x1) | (v < y0) | (v > y1)
    pts = cv2.goodFeaturesToTrack(
        gray_a, 256, 0.01, A.cell * 0.7, mask=allow.astype("uint8")
    )
    if pts is None:
        return 0.0, 0
    H = ground_warp(A.g, angle, shift)
    dst = cv2.perspectiveTransform(pts, H)[:, 0]
    use = B.supports(dst)
    use &= np.all((dst >= 8) & (dst < [w - 8, h - 8]), axis=1)
    if use.sum() < 12:
        return 0.0, int(use.sum())
    pts, dst = pts[use], dst[use]
    aligned = cv2.warpPerspective(
        gray_b, H, (w, h), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP
    )
    win = 2 * max(4, round(0.01 * h)) + 1
    q, good, err = cv2.calcOpticalFlowPyrLK(
        gray_a, aligned, pts, None, maxLevel=0, winSize=(win, win)
    )
    mapped = cv2.perspectiveTransform(q, H)[:, 0]
    delta = np.linalg.norm(mapped - dst, axis=1)
    ok = (good[:, 0] > 0) & (err[:, 0] < 17.0) & (delta < 2.0 * w / 1080.0)
    return float(ok.mean()), len(pts)


@dataclass
class Result:
    angle: float
    shift: np.ndarray
    support: float
    loss: float
    count: int
    old_loss: float
    ray_angle: float
    ray_score: float
    ray_margin: float
    accepted: bool
    verified: float
    corners: int
    seed: str


def propose(g, rays, origin, a, b, gray_a, gray_b, f_a, f_b, radius):
    box_a = visible_subject(f_a, g)
    box_b = visible_subject(f_b, g)
    A, B = Surface(g, gray_a, box_a), Surface(g, gray_b, box_b)
    if min(A.fit.sum(), B.fit.sum(), A.test.sum(), B.test.sum()) < 24:
        return None
    old = check(A, B, a, b)
    heading = rays.match(gray_a, gray_b, box_a, box_b)
    angle, score, margin = heading
    if score >= 0.45 and margin >= 0.12:
        seed = "distant"
        da = angle
    else:
        seed = "directions"
        da, peak, gap = texture_heading(A, B)
        if peak < 0.65 or gap < 0.12:
            return None
    if abs(da) >= 0.38:
        return None
    offset = coarse_offset(A, B, da, origin, radius)
    if offset is None:
        return None
    opt = refine(A, B, da, offset, origin, True)
    if opt is None:
        return None
    u, v = opt
    support, loss, n = check(A, B, u, v)
    accepted = (
        support > 0.70
        and n >= max(24, old[2] * 0.55)
        and abs(u) < 0.38
        and abs(u - da) < 0.04
        and (loss < 0.95 * old[1] or (loss < 8.0 and loss <= old[1]))
    )
    inliers, npts = 0.0, 0
    if accepted:
        inliers, npts = verify(gray_a, gray_b, A, B, u, v)
        accepted = inliers > 0.55 and npts >= 12
    return Result(
        u,
        v,
        support,
        loss,
        n,
        old[1],
        angle,
        score,
        margin,
        bool(accepted),
        inliers,
        npts,
        seed,
    )


def repair(path, track, motion, wh, max_frames, fps):
    """Revisit only rejected moving pairs. Accepted observations are immutable."""
    from .detect import replay

    w, h = map(int, wh)
    sx = w / track["width"]
    sy = h / track["height"]
    g = Ground(motion["horizon_px"] * sy, motion["focal_px"] * sx, w, h)
    frames = track["frames"]
    angle = np.array(motion["angle_rad"], float)
    shift = np.array(motion["translation_xz"], float)
    q = np.array(motion["inliers"], float)
    moving = np.asarray(motion["background_motion_px"]) > 0.32 * track["width"] / 1080
    lost = moving & ((q <= 0.42) | (np.abs(angle) >= 0.38))
    if not lost.any() or min(w, h) < 64:
        return motion
    times = np.array([f["t"] for f in frames])[1:][moving]
    if len(times) < 2:
        return motion
    radius = float(np.clip(4.5 * np.median(np.diff(times)), 0.30, 0.60))
    origin = range_hint(g, frames)
    rays = FarRays(g)
    previous = None
    index = 0
    accepted = []

    def push(rgb):
        nonlocal previous, index
        i = index
        index += 1
        gray = None
        if rgb is not None and ((i > 0 and lost[i - 1]) or (i < len(lost) and lost[i])):
            if rgb.shape[:2] != (h, w):
                raise ValueError("registration_dimensions")
            gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
        first, previous = previous, gray
        if first is None or gray is None or not lost[i - 1]:
            return
        k = i - 1
        r = propose(
            g,
            rays,
            origin,
            angle[k],
            shift[k],
            first,
            gray,
            frames[k],
            frames[i],
            radius,
        )
        if r is None or not r.accepted:
            return
        if not np.linalg.norm(rotate(origin, r.angle) + r.shift - origin) < radius:
            return
        accepted.append(
            dict(
                step=k,
                seed=r.seed,
                corners=r.corners,
                inliers=r.verified,
                angle_rad=float(r.angle),
                initial_angle_rad=float(angle[k]),
                initial_inliers=float(q[k]),
            )
        )
        angle[k], shift[k], q[k] = r.angle, r.shift, r.verified

    replay(path, track, max_frames, fps, push)
    audit = dict(attempted=int(lost.sum()), resolved=len(accepted), updates=accepted)
    diag = dict(motion["diagnostics"], direct_registration=audit)
    return dict(
        motion,
        angle_rad=angle.tolist(),
        translation_xz=shift.tolist(),
        inliers=q.tolist(),
        diagnostics=diag,
    )
