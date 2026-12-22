"""Deterministic articulated motion and two independent noisy pose observations."""

import numpy as np
from scipy.spatial.transform import Rotation

BODY = [0, 11, 12, 13, 14, 15, 16, 23, 24, 25, 26, 27, 28, 31, 32]


def motion(t):
    # An original exercise with alternating knee lifts, torso turns and arm swings.
    phase = 2 * np.pi * 0.68 * t
    n = len(t)
    p = np.zeros((n, 33, 3))
    hip = np.column_stack(
        (
            0.41 * np.sin(0.83 * t),
            0.03 * np.cos(2 * phase),
            4.35 + 0.45 * np.cos(0.66 * t),
        )
    )
    yaw = Rotation.from_euler("y", 0.5 * np.sin(1.35 * t[:, None])).as_matrix()
    p[:, :11] = np.array([0, -0.696, -0.080])
    for side, sign in enumerate([1.0, -1.0]):
        ang = sign * np.sin(phase)
        p[:, 7 + side] = [0.079 * sign, -0.688, 0.005]
        p[:, 11 + side] = [0.184 * sign, -0.51, 0]
        p[:, 23 + side] = [0.105 * sign, 0, 0]

        def limb(parent, child, length, angle, outward=0.0, side=side, sign=sign):
            p[:, child + side] = p[:, parent + side] + length * np.column_stack(
                (
                    sign * np.sin(outward) * np.ones(n),
                    np.cos(angle) * np.cos(outward),
                    np.sin(angle) * np.cos(outward),
                )
            )

        limb(11, 13, 0.307, 0.86 * ang + 0.15, 0.31)
        limb(13, 15, 0.259, 0.86 * ang - 0.67 - 0.25 * np.sin(phase * 1.5), 0.12)
        for j in (17, 19, 21):
            p[:, j + side] = p[:, 15 + side] + [
                sign * 0.01,
                0.042,
                -0.04 - (j - 17) * 0.007,
            ]
        lift = np.maximum(0.0, ang)
        limb(23, 25, 0.438, -1.12 * lift)
        limb(25, 27, 0.418, 0.36 * lift)
        p[:, 29 + side] = p[:, 27 + side] + [0, 0.073, 0.056]
        p[:, 31 + side] = p[:, 27 + side] + [0, 0.072, -0.182]
    return hip[:, None] + np.einsum("tij,tkj->tki", yaw, p)


def rig(fisheye=True):
    cameras = {}
    for key, center, angles, fx in [
        ("primary", [-0.17, -0.08, 0.03], [0.026, -0.048, 0.031], 876.0),
        ("secondary", [2.65, -0.37, 1.15], [0.093, 0.682, -0.106], 842.0),
    ]:
        R = Rotation.from_euler("xyz", angles).as_matrix()
        cameras[key] = dict(
            K=[[fx, 0, 539.5], [0, fx * 0.99, 399.5], [0, 0, 1]],
            R=R.tolist(),
            t=(-R @ center).tolist(),
            size=[1080, 800],
            D=(
                [0.04, -0.014, 0.001, -0.0002]
                if fisheye
                else [-0.14, 0.03, 0.001, -0.001, 0.003]
            ),
            fisheye=fisheye,
        )
    return cameras


def observe(t, camera, *, fps, seed, noise=True, offset=0.0, depth_scale=0.72):
    # Independent projection, with true camera-space depths saved only by the test.
    rng = np.random.default_rng(seed)
    cam = np.einsum("ij,tkj->tki", camera["R"], motion(t)) + camera["t"]
    local = cam - cam[:, 23:25].mean(axis=1, keepdims=True)
    width, height = camera["size"]
    K = np.asarray(camera["K"])
    xy = cam[..., :2] / cam[..., 2:]
    r2 = np.sum(xy**2, axis=-1)
    if camera["fisheye"]:
        theta = np.arctan(np.sqrt(r2))
        radial = theta + sum(
            v * theta ** (3 + 2 * i) for i, v in enumerate(camera["D"])
        )
        xy *= (radial / np.sqrt(r2))[..., None]
    else:
        k1, k2, p1, p2, k3 = camera["D"]
        u, v = xy[..., 0], xy[..., 1]
        delta = np.stack(
            [
                2 * p1 * u * v + p2 * (r2 + 2 * u * u),
                p1 * (r2 + 2 * v * v) + 2 * p2 * u * v,
            ],
            -1,
        )
        xy = xy * (1 + k1 * r2 + k2 * r2**2 + k3 * r2**3)[..., None] + delta
    px = xy * K.diagonal()[:2] + K[:2, 2]
    world = local.copy()
    if noise:
        px += rng.normal(0, 1.6, px.shape)
        world *= [0.94, 0.92, depth_scale]
        world += rng.normal(0, [0.024, 0.021, 0.05], world.shape)
        world -= world[:, 23:25].mean(1, keepdims=True)
    conf = np.full((*local.shape[:2], 1), 0.97)
    image = np.concatenate(
        (
            px / [width, height],
            local[..., 2:]
            * K[0, 0]
            / (width * cam[:, 23:25, 2:].mean(1, keepdims=True)),
            conf,
        ),
        -1,
    )
    raw = np.concatenate((world, conf), axis=-1)
    return dict(
        fps=fps,
        width=width,
        height=height,
        frames=[
            dict(t=float(time + offset), image=i.tolist(), world=w.tolist())
            for time, i, w in zip(t, image, raw, strict=True)
        ],
    ), local


def fixture(*, seed=7, noise=True, occlude=True, fps_b=30.0, offset=0.0, fisheye=True):
    cal = rig(fisheye)
    t = np.arange(180) / 30.0
    a, gt = observe(t, cal["primary"], fps=30.0, seed=seed, noise=noise)
    s = np.arange(int(6 * fps_b)) / fps_b
    b, _ = observe(
        s,
        cal["secondary"],
        fps=fps_b,
        seed=seed + 1,
        offset=offset,
        noise=noise,
        depth_scale=0.64,
    )
    masked = np.zeros((len(t), 33), bool)
    faulty = masked.copy()
    full = np.zeros(len(t), bool)
    if occlude:
        rng = np.random.default_rng(seed + 2)
        masked[20:48, [13, 15, 17, 19, 21]] = True
        masked[103:130, [26, 28, 30, 32]] = True
        full[65:72] = True
        faulty[[12, 51, 83, 151, 160], [15, 16, 25, 14, 31]] = True
        for i, frame in enumerate(a["frames"]):
            if full[i]:
                frame.update(image=[], world=[])
                continue
            for j in np.flatnonzero(masked[i] | faulty[i]):
                conf = 0.96 if faulty[i, j] else 0.04
                frame["image"][j] = [0.71, 0.28, 0.0, conf]
                frame["world"][j] = [*rng.uniform(-0.55, 0.55, 3).tolist(), conf]
        for j, frame in enumerate(b["frames"]):
            if 4.56 <= s[j] < 4.83:
                frame.update(image=[], world=[])
            elif 0.4 <= s[j] < 1.0:
                for k in (26, 28, 30, 32):
                    frame["image"][k] = [0.12, 0.65, 0.0, 0.07]
                    frame["world"][k] = [0.2, 0.12, 0.4, 0.07]
    return a, b, cal, gt, dict(hidden=masked, corrupt=faulty, dropout=full)


def errors(fuse, **settings):
    a, b, cal, gt, m = fixture(**settings)
    result, report = fuse(a, b, calibration=cal, offset_s=settings.get("offset", 0.0))

    def world(track):
        return np.array([fr["world"] or np.zeros((33, 4)) for fr in track["frames"]])

    raw, after = world(a), world(result)
    prior = raw.copy()
    uncal, fit = fuse(a, b, fit_orientation=True, offset_s=settings.get("offset", 0.0))
    for j in range(33):
        known = raw[:, j, 3] >= 0.5
        for axis in range(3):
            prior[:, j, axis] = np.interp(
                np.arange(len(raw)), np.flatnonzero(known), raw[known, j, axis]
            )
    # Unknowns in the linear interpolation baseline keep zero original visibility.
    orientation = world(uncal)
    body = np.zeros(gt.shape[:2], bool)
    body[:, BODY] = True
    present = body & ~m["dropout"][:, None]
    groups = {
        "all_present": present,
        "clean": present & ~m["hidden"] & ~m["corrupt"],
        "primary_occluded": present & m["hidden"],
        "primary_bad_match": present & m["corrupt"],
        "primary_absent": body & m["dropout"][:, None],
    }
    metrics = {}
    for key, mask in groups.items():
        if not mask.any():
            continue
        group = {"points": int(mask.sum())}
        for name, pred in (
            ("primary", raw),
            ("interpolated_primary", prior),
            ("orientation_only", orientation),
            ("fused", after),
        ):
            if key == "primary_absent" and name == "primary":
                continue
            error = 1000 * np.linalg.norm(pred[mask, :3] - gt[mask], axis=1)
            group[name] = dict(
                mpjpe_mm=float(error.mean()),
                p95_mm=float(np.percentile(error, 95)),
                confidence_ge_half=int((pred[mask, 3] >= 0.5).sum()),
            )
        metrics[key] = group
    metrics["wrist_excursion_ratio"] = float(
        np.ptp(after[:, 15, 2]) / np.ptp(gt[:, 15, 2])
    )
    metrics["recovered_frames"] = report["recovered_frames"]
    metrics["orientation_fit"] = fit
    return metrics
