"""Observation-only quality report, never boosted by kinematic imputation."""

import numpy as np

GROUPS = {
    "body": (11, 12, 23, 24),
    "LeftArm": (13, 15),
    "RightArm": (14, 16),
    "LeftLeg": (25, 27, 29, 31),
    "RightLeg": (26, 28, 30, 32),
}


def intervals(mask):
    edges = np.diff(np.r_[0, np.asarray(mask, dtype=np.int8), 0])
    return np.stack(
        (np.flatnonzero(edges == 1), np.flatnonzero(edges == -1)), axis=1
    ).tolist()


def evidence(track):
    frames = track["frames"]
    confidence = np.zeros((len(frames), 33))
    outside = np.zeros_like(confidence, bool)
    for i, frame in enumerate(frames):
        world = frame.get("world")
        if world is None or len(world) == 0:
            continue
        pts = np.asarray(world, float)
        confidence[i] = np.where(np.isfinite(pts).all(1), pts[:, 3].clip(0, 1), 0.0)
        image = frame.get("image")
        if image is not None and len(image):
            xy = np.asarray(image, float)[:, :2]
            outside[i] = ((xy < 0.0) | (xy > 1.0) | ~np.isfinite(xy)).any(1)
            confidence[i, outside[i]] = 0.0
    traces = {k: np.mean(confidence[:, v], axis=1) for k, v in GROUPS.items()}
    usable = (
        np.min([traces[k] for k in ("body", "LeftLeg", "RightLeg")], axis=0) >= 0.35
    )
    return {
        "visibility": {k: np.round(v, 3).tolist() for k, v in traces.items()},
        "low_visibility": {k: intervals(v < 0.5) for k, v in traces.items()},
        "out_of_frame": {
            k: intervals(outside[:, v].any(axis=1)) for k, v in GROUPS.items()
        },
        "weak_lower_body": intervals(~usable),
        "usable_lower_body_fraction": float(usable.mean()),
    }, usable
