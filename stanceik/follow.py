"""Third-person locomotion from fixed-pitch floor odometry and a pose track."""

from __future__ import annotations
import numpy as np
from scipy.spatial.transform import Rotation
from . import solver as s
from . import cadence, identity
from .floorflow import Ground, rotate, UnsupportedCamera


def camera(g, ang, shift, q, flow, dt, focus):
    # Estimate motion only from observations that allow coherent background tracking.
    # Anchor the update at the subject to avoid the yaw/translation coupling at turns.
    changed = flow > 0.32 * g.width / 1080
    reliable = changed & (q > 0.42) & (np.abs(ang) < 0.38)
    if reliable.sum() < 4:
        raise UnsupportedCamera("insufficient_floor_motion")
    d = np.broadcast_to(focus, shift.shape)
    local = rotate(d - shift, -ang) - d
    dx = np.column_stack([ang, local])
    bad = changed & ~reliable
    k = np.flatnonzero(reliable)
    for j in range(3):
        dx[bad, j] = np.interp(np.flatnonzero(bad), k, dx[k, j])
    dx[~changed] = 0
    yaw = -np.r_[0, np.cumsum(dx[:, 0])]
    scene = np.concatenate(
        [np.zeros((1, 2)), np.cumsum(rotate(dx[:, 1:], yaw[:-1]), axis=0)]
    )
    return yaw, scene


def recover(tr, g, ang, shift, q, flow, *, stabilize=True):
    fps, t, p, wc, im, ic, pixels = s._read(tr)
    n = len(t)
    if n < 10:
        raise UnsupportedCamera("short_recording")
    dt = np.median(np.diff(t))
    smooth = lambda x, sec: s._blur(x, sec, dt)
    flags = np.asarray(tr["ground_motion"].get("repeat_mask", np.zeros(n - 1, bool)))
    if flags.dtype.kind != "b" or flags.shape != (n - 1,):
        raise ValueError("invalid_repeat_mask")
    blocks = cadence.groups(t, flags)
    reversed_labels = (
        identity.reconcile(t, blocks, p, wc, im, ic) if stabilize else np.zeros(n, bool)
    )
    if blocks is not None:
        cadence.settle(t, blocks, p, wc)
        cadence.settle(t, blocks, im, ic)
    s._filter_landmarks(t, p, wc, im, ic, pixels)
    scale = np.clip(
        sum(sum(leg.lengths) for leg in s._bones(p, wc, dt)[2]) / 1.74, 0.45, 1.7
    )
    mid = im[:, 23:25].mean(1) * [1, -1] + np.asarray([g.width, g.height]) * 0.5
    mark = [29, 31, 30, 32]
    uv = im[:, mark] * [1, -1] + np.asarray([g.width, g.height]) * 0.5
    db = g.plane(mid)
    foot_plane = g.plane(uv)
    r = Rotation.from_euler("x", -np.arctan(g.tilt)).as_matrix()
    raw = s._bones(p, wc, dt)[3] @ r.T
    valid = (
        (ic[:, [23, 24]].min(1) > 0.55)
        & (ic[:, mark].max(1) > 0.55)
        & (mid[:, 1] > g.horizon + g.height * 0.075)
    )
    if valid.sum() < 10:
        raise UnsupportedCamera("insufficient_hip_visibility")
    floor = raw[:, :, 1].min(1)
    anchor = raw[np.arange(n), raw[:, :, 1].argmin(1)]
    df = foot_plane[:, :, 1].min(1)
    height = (-floor * db[:, 1] + anchor[:, 2]) / np.maximum(0.1, db[:, 1] - df)
    H = np.clip(np.median(height[valid]), 1.15 * scale, 3.6 * scale)
    hip_above = -np.quantile(floor[valid], 0.28)
    if np.quantile(np.abs(mid[valid, 0] / g.width - 0.5), 0.85) > 0.22:
        raise UnsupportedCamera("subject_not_followed")
    if np.median(np.abs(height[valid] - H)) > 0.30 * H:
        raise UnsupportedCamera("inconsistent_scale")
    focus = np.median(db[valid], axis=0) * (1.0 - hip_above / H)
    yaw, scene = camera(g, ang, shift, q, flow, dt, focus)
    if blocks is not None:
        scene = cadence.linear(scene, t, blocks[0])
        yaw = cadence.linear(yaw, t, blocks[0])
    xz = scene * H
    hip_delta = mid - np.median(mid[valid], axis=0)
    per_pixel = H * (focus[1] + g.tilt) / g.focal
    delta = smooth(hip_delta, 0.04)
    root = np.zeros((n, 3))
    root[:, [0, 2]] = smooth(
        xz + rotate(np.column_stack((delta[:, 0] * per_pixel, np.zeros(n))), yaw), 0.052
    ) * [1, -1]
    root[:, :] -= root[0]
    root[:, 1] = hip_above - np.clip(
        delta[:, 1] * per_pixel, -0.18 * scale, 0.23 * scale
    )
    theta = smooth(yaw, 0.043)
    R = Rotation.from_euler("y", theta[:, None]).as_matrix() @ r
    p = np.einsum("nti,nji->ntj", p, R)
    body, arms, legs, feet, foot_w = s._bones(p, wc, dt)
    # Virtual world observations of each foot-floor intersection.
    floor_points = (scene[:, None] + rotate(foot_plane - focus, yaw[:, None])) * H
    # The foot-plane estimate already has a smoothed detector trajectory.
    # A second velocity blur would delay toe-off and miss brief stances.
    f_speed = (
        np.linalg.norm(np.gradient(smooth(floor_points, 0.034), t, axis=0), axis=2)
        / scale
    )
    sole = feet + root[:, None]
    raw_speed = (
        np.linalg.norm(s._velocity(smooth(sole[:, :, [0, 2]], 0.052), t), axis=2)
        / scale
    )
    rel = (sole[:, :, 1] - sole[:, :, 1].min(1, keepdims=True)) / scale
    ground_height = sole[:, :, 1] / scale
    raw_speed = np.minimum(raw_speed, 5.0)
    f_speed = np.minimum(f_speed, 5.0)
    progress = np.linalg.norm(s._velocity(smooth(xz, 0.10), t), axis=1)[:, None] / scale
    vref = np.clip(0.72 + 0.68 * progress, 0.85, 3.65)
    stance = 0.28 * (f_speed / vref) ** 2 + 0.13 * (raw_speed / vref) ** 2
    bias = (
        0.20 * (rel / 0.093) ** 2 + 0.09 * (np.maximum(ground_height, 0.0) / 0.112) ** 2
    )
    other = np.repeat(stance.reshape(n, 2, 2).min(2)[:, ::-1], 2, axis=1)
    prior = np.clip((progress - 0.35) / 1.7, 0.0, 1.0)
    contest = (stance + 0.2) / (other + 0.2)
    cost = stance + bias + prior * (0.25 * contest + 0.14)
    mask = s._contact_path(cost, np.minimum(foot_w, ic[:, mark]), t, dt * 1.9)
    # Leave idle and flight phases unforced.
    if stabilize:
        from .heading import reconcile

        feet = reconcile(body, arms, legs, wc, root, t, dt, scale, floor_points)
        # Apply only local, bounded correction. Preserve measured world travel.
        weight = np.full(n, 0.9)
        adjusted = s._trajectory(t, root, weight, feet, mask, foot_w, scale, True, True)
        dx = adjusted - root
        root[:, 1] += np.clip(dx[:, 1], -0.065 * scale, 0.06 * scale)
        root[:, [0, 2]] += np.clip(
            (dx - smooth(dx, 0.22))[:, [0, 2]], -0.035 * scale, 0.035 * scale
        )
        root[:, [0, 2]] -= root[0, [0, 2]]
    joints = s._kinematics(
        t,
        dt,
        root,
        body,
        arms,
        legs,
        p,
        mask,
        foot_w,
        stabilize,
        scale,
        anchor_fit=True,
    )
    markers = [s + j for s in ("Left", "Right") for j in ("Heel", "Toe")]
    diag = {
        "root_displacement_m": (joints["Hips"][-1] - joints["Hips"][0]).tolist(),
        "frames": n,
        "stabilized": stabilize,
        "camera_model": "floor_flow",
        "unique_display_frames": int(len(blocks[0]) if blocks is not None else n),
        "bilateral_corrections": [
            [int(a), int(b)] for a, b in s._runs(reversed_labels)
        ],
        "contact_evidence": "floor_flow",
        "focal_px": float(g.focal),
        "horizon_px": float(g.horizon),
        "camera_height_m": float(H),
        "ground_normal_camera": r[1].tolist(),
        "estimated_camera_yaw_deg": np.degrees(theta).tolist(),
        "background_inlier_fraction": q.tolist(),
        "contact_intervals": {
            name: [[int(a), int(b)] for a, b in s._runs(mask[:, j])]
            for j, name in enumerate(markers)
        },
        "leg_lengths_m": {
            side: list(legs[i].lengths) for i, side in enumerate(("Left", "Right"))
        },
    }
    diag["missing_world_frames"] = int((wc.max(axis=1) <= 0.035).sum())
    diag["usable_image_frames"] = int(valid.sum())
    diag["unobserved_landmarks"] = [
        j for j in s._LANDMARKS if not np.any(wc[:, j] > 0.035)
    ]
    diag["path_length_m"] = float(
        np.linalg.norm(np.diff(joints["Hips"][:, [0, 2]], axis=0), axis=1).sum()
    )
    result = dict(
        t=t,
        fps=fps,
        joints=joints,
        contacts=mask.reshape(len(t), 2, 2).any(2),
        diagnostics=diag,
    )
    return result


def solve(track, *, stabilize=True):
    data = track.get("ground_motion")
    if not isinstance(data, dict) or data.get("format") != "stanceik/ground/1":
        raise ValueError("missing_ground_motion")
    n = len(track["frames"]) - 1

    def array(key, shape, limit, low):
        a = np.asarray(data.get(key), float)
        if (
            a.shape != shape
            or not np.isfinite(a).all()
            or (a < low).any()
            or (a > limit).any()
        ):
            raise ValueError("invalid_ground_motion")
        return a

    w, h = float(track["width"]), float(track["height"])
    if not (0 < w <= 32768 and 0 < h <= 32768):
        raise ValueError("invalid_frame_size")
    g = Ground(
        float(array("horizon_px", (), 0.35 * h, -0.3 * h)),
        float(array("focal_px", (), 6.1 * w, 0.14 * w)),
        w,
        h,
    )
    result = recover(
        track,
        g,
        array("angle_rad", (n,), 3.15, -3.15),
        array("translation_xz", (n, 2), 250.0, -250.0),
        array("inliers", (n,), 1.0, 0.0),
        array("background_motion_px", (n,), np.hypot(h, w) * 2, 0.0),
        stabilize=stabilize,
    )
    return result
