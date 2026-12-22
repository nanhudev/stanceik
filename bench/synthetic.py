"""Original procedural biped. Ground-truth schedules exist before camera projection or noise."""

import numpy as np
from scipy.ndimage import gaussian_filter1d
from scipy.spatial.transform import Rotation


def _ease(q):
    u = np.clip(q, 0.0, 1.0)
    return u * u * (3.0 - 2.0 * u)


def _step(cycles, side, stride, sole, rise):
    offset = 0.5 * side
    cycle = cycles + offset
    phase = cycle % 1.0
    heel_end, toe_start, toe_end = 0.465, 0.092, 0.615
    heel_on = phase <= heel_end
    toe_on = (phase >= toe_start) & (phase <= toe_end)
    flight = np.clip((phase - toe_end) / (1.0 - toe_end), 0.0, 1.0)
    pitch = 0.205 * (1 - _ease(phase / toe_start)) - 0.48 * _ease(
        (phase - heel_end) / (toe_end - heel_end)
    )
    pitch += 0.685 * _ease((flight - 0.1) / 0.77)
    forward = np.column_stack((np.zeros_like(phase), np.sin(pitch), np.cos(pitch)))
    up = np.column_stack((np.zeros_like(phase), np.cos(pitch), -np.sin(pitch)))
    anchor = (np.floor(cycle) - offset + 0.30) * stride - 0.062
    heel = np.zeros_like(forward)
    heel[:, 0] = (1 - 2 * side) * (0.098 + 0.018 * np.sin(np.pi * flight) ** 2)
    heel[:, 1] = (
        np.maximum(-sole * np.sin(pitch), 0) + rise * np.sin(np.pi * flight) ** 2
    )
    heel[:, 2] = (
        anchor
        + sole * (1 - np.cos(np.minimum(0, pitch))) * (1 - _ease(flight))
        + stride * _ease(flight)
    )
    return (
        heel,
        heel + sole * forward,
        heel + 0.062 * forward + 0.078 * up,
        heel_on,
        toe_on,
    )


def _knee(hip, ankle):
    # Build the reference shank in the sagittal plane from its angle to the hip ray.
    a, b = 0.453, 0.442
    v = hip - ankle
    d = np.linalg.norm(v, axis=1)
    assert d.max() < a + b
    straight = v / d[:, None]
    lateral = np.cross(straight, [0.0, 0.0, 1.0])
    lateral /= np.linalg.norm(lateral, axis=1, keepdims=True)
    angle = np.arccos((b * b + d * d - a * a) / (2 * b * d))
    tilt = Rotation.from_rotvec(lateral * angle[:, None])
    return ankle + b * tilt.apply(straight)


def _skeleton(t, stride, period, rise, start):
    cycles = t / period + start + 0.055 * np.sin(1.83 * t)
    a = 2 * np.pi * cycles
    root = np.column_stack(
        (
            0.024 * np.sin(a - 0.24),
            0.877 - 0.024 * np.cos(2 * a - 0.47),
            stride * cycles + 0.008 * np.sin(2 * a),
        )
    )
    chest = root + [0.0, 0.515, 0.027]
    neck = chest + [0.0, 0.0824, 0.00432]
    head = neck + [0.0, 0.156, 0.027]
    points = np.zeros((len(t), 33, 3))
    points[:, :11] = head[:, None, :] + [0.0, -0.007, 0.093]
    points[:, 7] = head + [0.071, 0.0, 0.0]
    points[:, 8] = head + [-0.071, 0.0, 0.0]
    points[:, 9:11, 1] -= 0.048
    markers = np.zeros((len(t), 4), bool)
    truth = {
        "Hips": root,
        "Spine": root + 0.48 * (chest - root),
        "Chest": chest,
        "Neck": neck,
        "Head": head,
    }
    for side, name in enumerate(("Left", "Right")):
        sign = 1 - 2 * side
        b = a + side * np.pi
        hip_angle = 0.085 * np.cos(a)
        shoulder_angle = -0.12 * np.cos(a)
        hip = root + sign * 0.093 * np.column_stack(
            (np.cos(hip_angle), 0 * a, np.sin(hip_angle))
        )
        shoulder = chest + sign * 0.192 * np.column_stack(
            (np.cos(shoulder_angle), 0 * a, np.sin(shoulder_angle))
        )
        swing = -0.43 * np.cos(b - 0.18)
        elbow = shoulder + 0.303 * np.column_stack(
            (0 * a, -np.cos(swing), np.sin(swing))
        )
        arm = swing + 0.43 + 0.11 * np.sin(b)
        wrist = elbow + 0.263 * np.column_stack((0 * a, -np.cos(arm), np.sin(arm)))
        heel, toe, ankle, ha, ta = _step(cycles, side, stride, 0.245, rise)
        knee = _knee(hip, ankle)
        markers[:, 2 * side] = ha
        markers[:, 2 * side + 1] = ta
        for j, key, pos in [
            (11, "Shoulder", shoulder),
            (13, "Elbow", elbow),
            (15, "Wrist", wrist),
            (23, "Hip", hip),
            (25, "Knee", knee),
            (27, "Ankle", ankle),
            (29, "Heel", heel),
            (31, "Toe", toe),
        ]:
            points[:, j + side] = truth[name + key] = pos
        points[:, [17 + side, 19 + side, 21 + side]] = wrist[:, None] + [
            0.0,
            -0.07,
            0.015,
        ]
    return points, truth, markers


def walk(
    seed=37,
    *,
    yaw=48.0,
    pitch=5.5,
    roll=-2.0,
    duration=5.3,
    fps=30,
    stride=1.13,
    period=1.08,
    start=0.17,
    rise=0.105,
    noise=0.012,
    gaps=True,
    weak=False,
    irregular=False,
    low_visibility=True,
):
    rng = np.random.default_rng(seed)
    t = np.arange(0, duration, 1 / fps)
    if irregular:
        t[1:] += rng.uniform(-0.17, 0.17, size=len(t) - 1) / fps
    points, bones, contacts = _skeleton(t, stride, period, rise, start)
    center = 0.5 * (bones["Hips"][0] + bones["Hips"][-1])
    center[1] = 0.0
    forward = Rotation.from_euler("y", yaw, degrees=True).as_matrix()
    points = (points - center) @ forward.T
    bones = {k: (v - center) @ forward.T for k, v in bones.items()}
    R = Rotation.from_rotvec(np.deg2rad([pitch, 0.0, roll])).as_matrix()
    camera = (points - [0.0, 1.42, 6.95]) @ R.T
    hip = (bones["Hips"] - [0.0, 1.42, 6.95]) @ R.T
    local = camera - hip[:, None]
    width, height, focal = 1440, 900, 1290.0
    mag = focal / (6.95 if weak else -camera[:, :, 2:3])
    img = np.concatenate((camera[:, :, :2], local[:, :, 2:]), axis=2) * mag
    vis = np.full((len(t), 33, 1), 0.96)
    if noise:
        local += rng.normal(0, noise, local.shape)
        # Slowly changing relative-pose bias, independent of absolute screen detections.
        drift = gaussian_filter1d(rng.normal(size=(len(t), 2, 3)), 1.75, axis=0)
        for i in range(2):
            local[:, 27 + i : 33 : 2] += 2.3 * noise * drift[:, i : i + 1]
        img += rng.normal(0, noise * 141, img.shape)
        vis -= rng.uniform(0, 0.13, vis.shape)
        if low_visibility:
            a, b = int(0.555 * len(t)), int(0.598 * len(t))
            local[a:b, 26:33:2] += [0.15, -0.18, 0.21]
            img[a:b, 26:33:2, :2] += [19.0, -24.0]
            vis[a:b, 26:33:2] = 0.025
            j = int(0.78 * len(t))
            local[j, 29] += [0.15, 0.12, -0.19]
    world = np.concatenate((local * [1.0, -1.0, -1.0], vis), axis=2)
    image = np.concatenate(
        (img / [width, -height, -width] + [0.5, 0.5, 0.0], vis), axis=2
    )
    frames = []
    for i, time in enumerate(t):
        skip = gaps and (
            0.225 < time / duration < 0.246 or 0.857 < time / duration < 0.872
        )
        frames.append(
            {
                "t": float(time),
                "world": [] if skip else world[i].tolist(),
                "image": [] if skip else image[i].tolist(),
            }
        )
    origin = bones["Hips"][0] * [1.0, 0.0, 1.0]
    ref = {
        "joints": {k: v - origin for k, v in bones.items()},
        "markers": contacts,
        "forward": forward[:, 2],
        "floor": R[:, 1],
        "focal": None if weak else focal,
    }
    return {"width": width, "height": height, "fps": float(fps), "frames": frames}, ref


def still_or_jump(jump=True, *, pivot=False):
    fps = 50
    t = np.arange(0, 2.0, 1 / fps)
    t0, duration = 0.82, 0.40
    phase = (t - t0) / duration
    flight = np.clip(phase, 0, 1)
    height = (
        0.5 * 9.81 * duration**2 * flight * (1 - flight) if jump else np.zeros(len(t))
    )
    dip = (
        (
            0.07 * np.sin(np.pi * np.clip((t - t0 + 0.38) / 0.38, 0, 1)) ** 2
            + 0.07 * np.sin(np.pi * np.clip((t - t0 - duration) / 0.38, 0, 1)) ** 2
        )
        if jump
        else 0.0
    )
    p = np.zeros((len(t), 33, 3))
    root_y = 0.945 + height - dip
    for j, side in enumerate((1, -1)):
        x = 0.10 * side
        hip = np.column_stack((np.full(len(t), x), root_y, np.zeros(len(t))))
        p[:, 23 + j] = hip
        p[:, 29 + j] = np.column_stack(
            (np.full(len(t), x), height, np.full(len(t), -0.062))
        )
        p[:, 31 + j] = p[:, 29 + j] + [0, 0, 0.245]
        p[:, 27 + j] = p[:, 29 + j] + [0, 0.078, 0.062]
        if pivot and j == 0:
            # One toe stays put while the heel lifts, rotates, then lands at a different point.
            yaw = -0.70 * _ease((t - 0.68) / 0.66)
            tilt = 0.36 * _ease((t - 0.42) / 0.22) * (1 - _ease((t - 1.37) / 0.22))
            turn = Rotation.from_euler("y", yaw[:, None]) * Rotation.from_euler(
                "x", tilt[:, None]
            )
            p[:, 29] = p[:, 31] + turn.apply([0.0, 0.0, -0.245])
            p[:, 27] = p[:, 29] + turn.apply([0.0, 0.078, 0.062])
        p[:, 25 + j] = _knee(hip, p[:, 27 + j])
        p[:, 11 + j] = hip + [x, 0.52, 0]
        p[:, 13 + j] = p[:, 11 + j] + [x, -0.29, -0.025]
        p[:, 15 + j] = p[:, 13 + j] + [0.025 * side, -0.19, 0.179]
        p[:, 7 + j] = hip + [-0.025 * side, 0.77, 0]
    p[:, 0] = 0.5 * (p[:, 7] + p[:, 8]) + [0, 0, 0.097]
    for part in (slice(1, 7), slice(9, 11)):
        p[:, part] = p[:, 0:1]
    p[:, 17:23] = p[:, [15, 16] * 3]
    root = 0.5 * (p[:, 23] + p[:, 24])
    R = Rotation.from_rotvec([0.045, 0, -0.05]).as_matrix()
    local = (p - root[:, None]) @ R.T
    view = (p - [0.0, 1.35, 5.0]) @ R.T
    proj = view[:, :, :2] * 1100.0 / (-view[:, :, 2:3])
    vis = np.full((len(t), 33, 1), 0.98)
    world = np.concatenate((local * [1.0, -1.0, -1.0], vis), axis=2)
    im = np.concatenate(
        (proj / [1280, -720] + 0.5, -local[:, :, 2:3] / 5.0, vis), axis=2
    )
    frames = [
        {"t": float(time), "world": a.tolist(), "image": b.tolist()}
        for time, a, b in zip(t, world, im)
    ]
    return {"width": 1280, "height": 720, "fps": fps, "frames": frames}, height
