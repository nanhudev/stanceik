"""File-level boundary between optional video measurement, solving and export."""

import json
from pathlib import Path
import numpy as np

from .model_setup import DEFAULT_MODEL
from .solver import solve
from .rig import make_rig, check_roundtrip
from .export import save
from .game import game_export
from .evidence import evidence

MARKERS = ("LeftHeel", "LeftToe", "RightHeel", "RightToe")


def support_mask(result):
    mask = np.zeros((len(result["t"]), 4), bool)
    for j, key in enumerate(MARKERS):
        for a, b in result["diagnostics"]["contact_intervals"][key]:
            mask[a:b, j] = True
    return mask


def motion_stats(rig, mask):
    roots = rig.bones[0].position
    points = np.stack([rig.bones[rig.indices[k]].position for k in MARKERS], axis=1)
    hold = mask[1:] & mask[:-1]
    steps = np.linalg.norm(np.diff(points[:, :, [0, 2]], axis=0), axis=2)
    dt = np.diff(rig.time)
    sec = float(np.sum(hold * dt[:, None]))
    slide = float(np.sum(steps * hold)) * 100 / sec if sec else None
    return {
        "stance_marker_seconds": sec,
        "slip_cm_s": slide,
        "hip_displacement_m": float(np.linalg.norm((roots[-1] - roots[0])[[0, 2]])),
        "floor_min_m": float(points[:, :, 1].min()),
    }


def process(
    source,
    out,
    *,
    model=DEFAULT_MODEL,
    max_frames=900,
    fps=30,
    focal_px=None,
    progress=None,
    reference_contacts=None,
    assist=None,
    calibration=None,
    offset_s=0.0,
    prior=None,
    follow_camera=False,
):
    report_step = progress or (lambda s: None)
    path = Path(source)
    dest = Path(out)
    if dest.exists() and (not dest.is_dir() or any(dest.iterdir())):
        raise ValueError("destination_not_empty")

    tracker = None
    if follow_camera:
        if assist is not None:
            raise ValueError("choose_one_camera_mode")
        if path.suffix.lower() != ".json":
            from .floorflow import Tracker

            tracker = Tracker(retry=True)

    def read_track(filename):
        if filename.suffix.lower() == ".json":
            if filename.stat().st_size > 32_000_000:
                raise ValueError("track_too_large")
            data = json.loads(filename.read_bytes())
        else:
            report_step("extract")
            from .detect import detect

            data = detect(
                filename,
                Path(model),
                max_frames=max_frames,
                target_fps=fps,
                observe=tracker.push if tracker is not None else None,
            )
        if (
            not isinstance(data, dict)
            or not isinstance(data.get("frames"), list)
            or not 2 <= len(data["frames"]) <= 3600
        ):
            raise ValueError("sample_count")
        stamp = np.asarray(
            [
                row.get("t", i / float(data["fps"]))
                for i, row in enumerate(data["frames"])
            ],
            float,
        )
        if (
            not np.all(np.isfinite(stamp))
            or np.any(np.diff(stamp) < 1 / 1000)
            or np.ptp(stamp) > 180
        ):
            raise ValueError("timestamps")
        return data

    original = read_track(path)
    track = original
    mode = "track" if path.suffix.lower() == ".json" else "video"
    extras = {}
    if assist is not None:
        from .fusion import fuse

        partner = read_track(Path(assist))
        track, extras["assistance"] = fuse(
            original,
            partner,
            calibration=calibration,
            offset_s=offset_s,
            fit_orientation=calibration is None,
        )
    elif calibration is not None or offset_s:
        raise ValueError("missing_assist")
    report_step("processing")
    if prior is not None:
        from .repair import repair, read_weights

        track, extras["repair"] = repair(track, read_weights(prior))
    solved = None
    if follow_camera:
        from .floorflow import estimate, UnsupportedCamera
        from .follow import solve as moving

        try:
            augmented = track
            if tracker is not None:
                camera = estimate(tracker.observations(), track, focal_px=focal_px)
                from .registration import repair as register

                camera = register(path, original, camera, tracker.wh, max_frames, fps)
                recovered, attempt = tracker.opening.recover(track, model)
                if attempt is not None:
                    camera["diagnostics"]["reacquisition"] = attempt
                augmented = dict(recovered, ground_motion=camera)
            before = moving(augmented, stabilize=False)
            after = moving(augmented)
            track = augmented
            solved = True
            extras["follow_camera"] = {
                "applied": True,
                "calibration": track["ground_motion"].get("diagnostics", {}),
            }
        except UnsupportedCamera as exc:
            extras["follow_camera"] = {"applied": False, "reason": str(exc)}
    if not solved:
        before = solve(track, stabilize=False, focal_px=focal_px)
        after = solve(track, stabilize=True, focal_px=focal_px)
    if np.ptp(after["t"]) > 180:
        raise ValueError("duration")
    reference = reference_contacts is not None
    mask = np.asarray(reference_contacts, bool) if reference else support_mask(after)
    if mask.shape != (len(after["t"]), 4):
        raise ValueError("marker_shape")
    report = {
        "format": "stanceik/1",
        "source": mode,
        "fps": after["fps"],
        "time": (after["t"] - after["t"][0]).tolist(),
        "contacts": after["contacts"].astype(int).tolist(),
        "measured_on": "reference" if reference else "estimated",
        "diagnostics": after["diagnostics"],
    }
    report.update(extras)
    report["evidence"], usable = evidence(original)
    report_step("exporting")
    dest.mkdir(parents=True, exist_ok=True)
    for key, result in [("before", before), ("motion", after)]:
        rig = make_rig(result)
        keys = None
        if solved and key == "motion":
            from .subframes import rotations

            keys = rotations(rig, support_mask(after))
            report["leg_rotation_samples"] = {
                k: len(pair[0]) for k, pair in keys.items()
            }
        save(rig, dest, key, leg_keys=keys)
        report[key] = motion_stats(rig, mask)
        report[key]["max_joint_fit_error_m"] = check_roundtrip(rig, result)
    game = game_export(rig, dest, usable, leg_keys=keys)
    report["stride"] = game["stride"]
    if track is not original:
        (dest / "observed.json").write_text(
            json.dumps(original, allow_nan=False, separators=(",", ":")) + "\n"
        )
    (dest / "track.json").write_text(
        json.dumps(track, allow_nan=False, separators=(",", ":")) + "\n"
    )
    (dest / "report.json").write_text(
        json.dumps(report, indent=2, allow_nan=False) + "\n"
    )
    return report
