"""Numerical evaluation from procedural reference trajectories and independent plant labels."""

import json

import numpy as np

if __package__:
    from stanceik.solver import solve
    from .synthetic import still_or_jump, walk
else:
    from stanceik.solver import solve
    from synthetic import still_or_jump, walk


CASES = {
    "clean_diagonal": {"noise": 0.0, "gaps": False},
    "diagonal": {"seed": 37},
    "toward": {
        "seed": 117,
        "yaw": 7.0,
        "pitch": 7.2,
        "roll": 1.5,
        "period": 1.14,
        "stride": 1.19,
    },
    "side": {
        "seed": 932,
        "yaw": 86.0,
        "pitch": 3.0,
        "roll": -3.4,
        "period": 0.99,
        "stride": 1.06,
        "fps": 40,
    },
    "away_irregular": {
        "seed": 721,
        "yaw": -124.0,
        "pitch": -1.0,
        "roll": 3.0,
        "fps": 24,
        "irregular": True,
    },
    "weak_depth": {"seed": 88, "weak": True, "yaw": 10.0, "pitch": 4.0, "roll": -2.0},
}
MARKERS = ("LeftHeel", "LeftToe", "RightHeel", "RightToe")
EDGES = [("Hips", "Spine"), ("Spine", "Chest"), ("Chest", "Neck"), ("Neck", "Head")]
EDGES += [
    (a if a in ("Hips", "Chest") else side + a, side + b)
    for side in ("Left", "Right")
    for a, b in (
        ("Hips", "Hip"),
        ("Hip", "Knee"),
        ("Knee", "Ankle"),
        ("Ankle", "Toe"),
        ("Ankle", "Heel"),
        ("Heel", "Toe"),
        ("Chest", "Shoulder"),
        ("Shoulder", "Elbow"),
        ("Elbow", "Wrist"),
    )
]


def _segments(labels):
    edges = np.diff(np.r_[0, labels, 0])
    return zip(np.flatnonzero(edges == 1), np.flatnonzero(edges == -1))


def _f1(gt, pred):
    return (
        2
        * np.count_nonzero(gt & pred)
        / max(1, np.count_nonzero(gt) + np.count_nonzero(pred))
    )


def _rms(v):
    return np.sqrt(np.mean(np.sum(v**2, axis=-1)))


def _amplitude(v):
    return np.percentile(v, 95) - np.percentile(v, 5)


def score(result, ref):
    x, truth, mask = result["joints"], ref["joints"], ref["markers"]
    t = result["t"]
    dt = np.diff(t)
    p = np.stack([x[k] for k in MARKERS], axis=1)
    exact = np.stack([truth[k] for k in MARKERS], axis=1)
    # Use ALL reference plant pairs regardless of predicted contact, missing observations, or confidence.
    still = mask[:-1] & mask[1:]
    assert np.max(np.linalg.norm(np.diff(exact, axis=0)[still], axis=-1)) < 1e-10
    delta = np.linalg.norm(np.diff(p[:, :, [0, 2]], axis=0), axis=-1)
    slip = delta[still] / np.broadcast_to(dt[:, None], still.shape)[still]
    errors = []
    for j in range(4):
        for a, b in _segments(mask[:, j]):
            stance = p[a:b, j][:, [0, 2]]
            errors.extend(stance - stance.mean(axis=0))
    diag = result["diagnostics"]
    pred = np.zeros_like(mask)
    for i, k in enumerate(MARKERS):
        for a, b in diag["contact_intervals"][k]:
            pred[a:b, i] = True
    hips, gt = x["Hips"], truth["Hips"]
    travel = (hips[-1] - hips[0]) @ ref["forward"]
    source = (gt[-1] - gt[0]) @ ref["forward"]
    swing = ~mask.reshape(len(t), 2, 2).any(axis=2)
    swing_pairs = np.repeat(swing[:-1] & swing[1:], 2, axis=1)
    toes = p[:, 1::2, 1][swing]
    toe_gt = exact[:, 1::2, 1][swing]
    gt_speed = np.linalg.norm(np.diff(gt, axis=0), axis=1) / dt
    root_speed = np.linalg.norm(np.diff(hips, axis=0), axis=1) / dt
    bone_variation = max(np.ptp(np.linalg.norm(x[a] - x[b], axis=1)) for a, b in EDGES)
    gt_rel = [truth[name] - gt for name in truth if name != "Hips"]
    rel = [x[name] - hips for name in truth if name != "Hips"]
    relative_error = np.linalg.norm(np.stack(rel) - np.stack(gt_rel), axis=-1)
    return {
        "stance_pairs": int(still.sum()),
        "stance_seconds": float(np.sum(dt[:, None] * still)),
        "root_speed_peak_ratio": float(root_speed.max() / gt_speed.max()),
        "slip_cm_s": float(100 * delta[still].sum() / np.sum(dt[:, None] * still)),
        "slip_p95_cm_s": float(100 * np.percentile(slip, 95)),
        "stance_scatter_cm": float(100 * _rms(np.asarray(errors))),
        "plant_height_mae_cm": float(100 * np.abs(p[:, :, 1][mask]).mean()),
        "worst_floor_penetration_cm": float(100 * max(0.0, -p[:, :, 1].min())),
        "foot_contact_f1": float(_f1(~swing, result["contacts"])),
        "marker_contact_f1": float(_f1(mask, pred)),
        "forward_m": float(travel),
        "true_forward_m": float(source),
        "forward_ratio": float(travel / source),
        "root_rmse_cm": float(100 * _rms(hips - gt)),
        "swing_path_ratio": float(
            np.linalg.norm(np.diff(p, axis=0), axis=2)[swing_pairs].sum()
            / np.linalg.norm(np.diff(exact, axis=0), axis=2)[swing_pairs].sum()
        ),
        "root_height_p90_cm": float(100 * _amplitude(hips[:, 1])),
        "true_height_p90_cm": float(100 * _amplitude(gt[:, 1])),
        "swing_toe_p90_ratio": float(
            np.percentile(toes, 90) / np.percentile(toe_gt, 90)
        ),
        "relative_joint_mae_cm": float(100 * relative_error.mean()),
        "bone_range_m": float(bone_variation),
        "ground_error_deg": float(
            np.rad2deg(
                np.arccos(
                    np.clip(ref["floor"] @ diag["ground_normal_camera"], -1.0, 1.0)
                )
            )
        ),
        "focal_px": diag["focal_px"],
        "model": diag["camera_model"],
    }


def evaluate(options):
    track, ref = walk(**options)
    return {
        key: score(solve(track, stabilize=on), ref)
        for key, on in [("before", False), ("after", True)]
    }


def holdout_cases():
    rng = np.random.default_rng(791402)
    for i in range(16):
        yield {
            "seed": 1200 + i,
            "duration": float(rng.uniform(3.9, 5.6)),
            "fps": int(rng.choice([24, 30, 40, 50])),
            "yaw": float(rng.uniform(-179.0, 179.0)),
            "pitch": float(rng.uniform(-4.0, 9.0)),
            "roll": float(rng.uniform(-4.0, 4.0)),
            "period": float(rng.uniform(0.97, 1.22)),
            "stride": float(rng.uniform(0.94, 1.21)),
            "rise": float(rng.uniform(0.076, 0.136)),
            "noise": float(rng.uniform(0.007, 0.016)),
            "start": float(rng.uniform(0.0, 1.0)),
            "irregular": bool(i % 2),
        }


def summarize(comparisons):
    summary = {}
    for mode in ("before", "after"):
        group = [item[mode] for item in comparisons]
        seconds = [r["stance_seconds"] for r in group]
        travel = [r["forward_ratio"] for r in group]
        summary[mode] = {
            "clips": len(group),
            "stance_pairs": sum(r["stance_pairs"] for r in group),
            "stance_seconds": float(sum(seconds)),
            "pooled_slip_cm_s": float(
                np.average([r["slip_cm_s"] for r in group], weights=seconds)
            ),
            "travel_ratio_min_max": [min(travel), max(travel)],
            "median_abs_travel_error_pct": float(
                np.median(np.abs(np.array(travel) - 1)) * 100
            ),
            "median_root_rmse_cm": float(np.median([r["root_rmse_cm"] for r in group])),
            "max_root_rmse_cm": float(max(r["root_rmse_cm"] for r in group)),
            "mean_foot_contact_f1": float(
                np.mean([r["foot_contact_f1"] for r in group])
            ),
            "mean_marker_contact_f1": float(
                np.mean([r["marker_contact_f1"] for r in group])
            ),
            "median_swing_path_ratio": float(
                np.median([r["swing_path_ratio"] for r in group])
            ),
            "median_relative_joint_mae_cm": float(
                np.median([r["relative_joint_mae_cm"] for r in group])
            ),
            "median_ground_error_deg": float(
                np.median([r["ground_error_deg"] for r in group])
            ),
            "median_swing_height_ratio": float(
                np.median([r["swing_toe_p90_ratio"] for r in group])
            ),
            "median_bob_ratio": float(
                np.median(
                    [r["root_height_p90_cm"] / r["true_height_p90_cm"] for r in group]
                )
            ),
            "max_bone_range_m": max(r["bone_range_m"] for r in group),
            "max_floor_penetration_cm": max(
                r["worst_floor_penetration_cm"] for r in group
            ),
        }
    summary["slip_reduction_pct"] = 100 * (
        1 - summary["after"]["pooled_slip_cm_s"] / summary["before"]["pooled_slip_cm_s"]
    )
    return summary


def controls():
    still = solve(still_or_jump(False)[0])
    jump_track, height = still_or_jump(True)
    jump = solve(jump_track)
    pivot = solve(still_or_jump(False, pivot=True)[0])
    heel = pivot["joints"]["LeftHeel"]
    toe = pivot["joints"]["LeftToe"]
    return {
        "stationary_max_root_range_m": float(
            np.ptp(still["joints"]["Hips"], axis=0).max()
        ),
        "jump_apex_reference_m": float(height.max()),
        "jump_apex_solved_m": float(jump["joints"]["LeftHeel"][:, 1].max()),
        "contacts_above_5cm": int(jump["contacts"][height > 0.05].sum()),
        "pivot_heel_displacement_reference_m": float(2 * 0.245 * np.sin(0.7 / 2)),
        "pivot_heel_displacement_solved_m": float(np.linalg.norm(heel[-1] - heel[0])),
        "pivot_max_toe_drift_m": float(np.linalg.norm(toe - toe[0], axis=1).max()),
    }


def report():
    cases = {name: evaluate(opts) for name, opts in CASES.items()}
    holdout = [{"options": opts, **evaluate(opts)} for opts in holdout_cases()]
    return {
        "noisy_perspective": summarize(
            [cases[key] for key in ("diagonal", "toward", "side", "away_irregular")]
        ),
        "held_out_perspective": summarize(holdout),
        "controls": controls(),
        "cases": cases,
        "held_out": holdout,
    }


if __name__ == "__main__":
    print(json.dumps(report(), indent=2, allow_nan=False))
