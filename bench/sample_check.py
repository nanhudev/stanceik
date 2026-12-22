"""Run detection on a supplied, approved motion sample and audit its saved track."""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
from statistics import median
from time import perf_counter

from stanceik.detect import DEFAULT_MODEL, detect, save_track

HERE = Path(__file__).resolve().parent
EXTREMITIES = (15, 16, 27, 28)
BODY = (0, 11, 12, 13, 14, 15, 16, 23, 24, 25, 26, 27, 28, 31, 32)


def audit(track: dict) -> dict:
    if set(track) != {"width", "height", "fps", "frames"}:
        raise ValueError("Incorrect track keys")
    if (
        not math.isfinite(track["fps"])
        or track["fps"] <= 0
        or min(track["width"], track["height"]) <= 0
    ):
        raise ValueError("Invalid track dimensions or cadence")
    rows = track["frames"]
    if not rows or rows[0]["t"] != 0:
        raise ValueError("Expected samples starting at t=0")
    times = [r["t"] for r in rows]
    if not all(math.isfinite(t) for t in times) or any(
        a >= b for a, b in zip(times, times[1:])
    ):
        raise ValueError("Invalid sample times")
    present = []
    visibility = []
    longest = gap = full_body = 0
    for index, row in enumerate(rows):
        if set(row) != {"t", "world", "image"}:
            raise ValueError(f"Incorrect frame keys at {index}")
        if row["world"] == row["image"] == []:
            gap += 1
            longest = max(gap, longest)
            continue
        gap = 0
        for key in ("image", "world"):
            points = row[key]
            if len(points) != 33:
                raise ValueError(f"Incomplete {key} landmarks at {index}")
            for p in points:
                if (
                    len(p) != 4
                    or not all(math.isfinite(v) for v in p)
                    or not 0 <= p[3] <= 1
                ):
                    raise ValueError(f"Invalid {key} landmark at {index}")
        present.append(row)
        body = [row["image"][k] for k in BODY]
        visibility.extend(p[3] for p in body)
        if all(0 <= p[0] <= 1 and 0 <= p[1] <= 1 and p[3] >= 0.5 for p in body):
            full_body += 1
    # These spans describe model output, not physical accuracy or identity.
    spans = {}
    for k in EXTREMITIES:
        xyz = [r["world"][k][:3] for r in present if r["world"][k][3] >= 0.5]
        if xyz:
            spans[str(k)] = [round(max(axis) - min(axis), 5) for axis in zip(*xyz)]
    return {
        "frames": len(rows),
        "sampled_duration_s": round(times[-1] + 1 / track["fps"], 4),
        "poses": len(present),
        "missing": len(rows) - len(present),
        "max_missing_run": longest,
        "in_frame_and_visible": full_body,
        "median_body_visibility": round(median(visibility), 5) if visibility else None,
        "world_xyz_span_m": spans,
    }


def run_sample(video: Path, model: Path, output: Path) -> dict:
    if output.resolve() in (video.resolve(), model.resolve()):
        raise ValueError("Output must be distinct from the input files")
    start = perf_counter()
    track = detect(video, model)
    elapsed = perf_counter() - start
    stats = audit(track)
    if not stats["poses"]:
        raise ValueError(
            "No pose in the sample. Existing integration track left unchanged."
        )
    save_track(track, output)
    saved = json.loads(output.read_text(encoding="utf-8"))
    if saved != track or audit(saved) != stats:
        raise RuntimeError("Track failed JSON readback")
    return {
        "width": track["width"],
        "height": track["height"],
        "fps": track["fps"],
        **stats,
        "inference_s_including_startup": round(elapsed, 3),
        "bytes": output.stat().st_size,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("video", type=Path)
    parser.add_argument("--model", type=Path, default=DEFAULT_MODEL)
    parser.add_argument("--output", "-o", type=Path, default=HERE / "track.json")
    ns = parser.parse_args()
    try:
        print(json.dumps(run_sample(ns.video, ns.model, ns.output), indent=2))
    except (OSError, RuntimeError, ValueError) as exc:
        parser.error(str(exc))
