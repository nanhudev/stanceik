"""Scoring external gameplay without using solver contacts as reference data.

The single O3DE recording supplies 12 excerpts, not 12 independent sources.
Labels describe visible support inferred from selected display updates. They
are not force plate data, metric coordinates, or a held-out test of a model.
"""

from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
import numpy as np
from stance_retarget.motion import load_clip

ANNOTATIONS = Path(__file__).parent / "data" / "o3de.json"
MARKERS = ["LeftHeel", "LeftToe", "RightHeel", "RightToe"]
LABELS = json.loads(ANNOTATIONS.read_text(encoding="utf-8"))


def samples(start, stop, high):
    def state(c):
        return [
            None if v == "?" or (high and c.islower()) else int(v)
            for v in LABELS["codes"][c.upper()]
        ]

    for a, b, left, right in LABELS["samples"]:
        if start <= a < stop:
            yield a - start, b - start, state(left) + state(right)


def confusion(ref, pred):
    if ref is None:
        return np.zeros(4, int)
    return np.eye(4, dtype=int)[(1 - int(ref)) * 2 + (1 - int(pred))]


def summary(counts):
    tp, fn, fp, tn = map(int, counts)
    total = tp + fn + fp + tn

    def ratio(a, b):
        return a / b if b else None

    return dict(
        scored=total,
        tp=tp,
        fp=fp,
        fn=fn,
        tn=tn,
        accuracy=ratio(tp + tn, total),
        precision=ratio(tp, tp + fp),
        recall=ratio(tp, tp + fn),
        f1=ratio(2 * tp, 2 * tp + fp + fn),
    )


def classification(report, readings):
    stamps = np.array(report["time"])
    foot = np.asarray(report["contacts"])
    marker = np.zeros((len(foot), 4), bool)
    for k, name in enumerate(MARKERS):
        for a, b in report["diagnostics"]["contact_intervals"][name]:
            marker[a:b, k] = True
    if foot.shape != (len(stamps), 2) or not np.allclose(
        stamps, np.arange(len(foot)) / 30, atol=0.00001, rtol=0
    ):
        raise ValueError("unexpected timestamps")
    tally = np.zeros((2, 4), int)
    for frame, _, ref in readings:
        for side in [0, 1]:
            tally[0] += confusion(ref[side * 3], foot[frame, side])
            for j in [0, 1]:
                tally[1] += confusion(
                    ref[side * 3 + 1 + j], marker[frame, side * 2 + j]
                )
    return tally


def spans(readings):
    for (a, b, p), (next_frame, _, q) in zip(readings, readings[1:]):
        if b != next_frame:
            continue
        for j, k in enumerate([1, 2, 4, 5]):
            if p[k] == q[k] == 1:
                yield a, b, j


def travel(clip, readings, substeps):
    # Independent GLB readback, including linearly translated / SLERP
    # interpolated in-betweens. Do not bridge a gap or a split boundary.
    result = np.zeros(4, float)
    for a, b, j in spans(readings):
        section = slice(a * substeps, b * substeps + 1)
        marker = clip.points[MARKERS[j]][section]
        if len(marker) != (b - a) * substeps + 1:
            raise ValueError("truncated")
        distance = np.linalg.norm(np.diff(marker[:, [0, 2]], axis=0), axis=1).sum()
        result += np.array([1, (b - a) / 30, distance, np.abs(marker[:, 1]).mean()])
    return result


def metrics(row):
    n, sec, d, h = row.tolist()
    return dict(
        spans=int(n),
        marker_seconds=sec,
        slip_cm_s=100 * d / sec if sec else None,
        clearance_cm=100 * h / n if n else None,
    )


def measure(directory):
    by_take = {}
    labels = {"high": True, "high_medium": False}
    totals = {k: np.zeros((2, 4), int) for k in labels}
    distances = {k: {hz: np.zeros(4, float) for hz in (30, 90)} for k in labels}
    fps = LABELS["fps"]
    for i, (name, (a, b)) in enumerate(LABELS["splits"].items(), 1):
        path = directory / f"{i:02d}"
        report = json.loads((path / "report.json").read_text())
        if len(report["time"]) != b - a:
            raise ValueError("incomplete take")
        clips = {
            hz: load_clip(path / "motion.glb", contacts="infer", fps=hz)
            for hz in (30, 90)
        }
        for hz, clip in clips.items():
            if len(clip.time) != (b - a - 1) * hz // fps + 1:
                raise ValueError("duration")
            if not np.allclose(clip.time, np.arange(len(clip.time)) / hz, atol=2e-6):
                raise ValueError("timebase")
        row = dict(
            clip=name,
            input_frames=[a, b],
            applied=bool(report.get("follow_camera", {}).get("applied")),
        )
        for k, high in labels.items():
            reads = list(samples(a, b, high))
            tally = classification(report, reads)
            totals[k] += tally
            item = dict(feet=summary(tally[0]), markers=summary(tally[1]))
            for hz, clip in clips.items():
                data = travel(clip, reads, hz // fps)
                distances[k][hz] += data
                item[str(hz)] = metrics(data)
            row[k] = item
        by_take[path.name] = row
    overall = {}
    for k, t in totals.items():
        overall[k] = dict(
            feet=summary(t[0]),
            markers=summary(t[1]),
            **{str(hz): metrics(q) for hz, q in distances[k].items()},
        )
    return dict(
        format="stanceik/gameplay/1",
        origin=LABELS["origin"],
        credit=LABELS["credit"],
        license=LABELS["license_url"],
        input_sha256=LABELS["sha256"],
        annotations_sha256=hashlib.sha256(ANNOTATIONS.read_bytes()).hexdigest(),
        unique_recordings=1,
        reviewed_updates=len(LABELS["samples"]),
        overall=overall,
        clips=by_take,
    )


def prepare(source, out, cast=False):
    from stanceik.workflow import process

    if hashlib.sha256(source.read_bytes()).hexdigest() != LABELS["sha256"]:
        raise ValueError("Expected original recording: " + LABELS["origin"])
    out.mkdir(parents=True, exist_ok=False)
    for i, (a, b) in enumerate(LABELS["splits"].values(), 1):
        file = out / f"{i:02d}.mp4"
        copy_passage(source, file, a, b, 30.0)
        for mode in ["fixed", "follow"]:
            process(file, out / mode / file.stem, follow_camera=mode == "follow")
            if cast:
                from stanceik.cast import bake

                bake(out / mode / file.stem)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("directory", type=Path)
    parser.add_argument("--source", type=Path)
    parser.add_argument("--cast", action="store_true")
    args = parser.parse_args()
    if args.source:
        prepare(args.source, args.directory, args.cast)
    results = {mode: measure(args.directory / mode) for mode in ("fixed", "follow")}
    print(json.dumps(results, indent=2, allow_nan=False))


def packets(source: Path):
    import av

    with av.open(str(source), mode="r") as c:
        s = c.streams.video[0]
        for p in c.demux(s):
            if p.size:
                yield hashlib.sha256(bytes(p)).digest()


def copy_passage(source: Path, target: Path, start: int, end: int, fps: float):
    if target.exists():
        raise FileExistsError(target)
    hashes = []
    import av

    with (
        av.open(str(source), mode="r") as src,
        av.open(str(target), mode="w", format="mp4") as dst,
    ):
        old = src.streams.video[0]
        new = dst.add_stream_from_template(old)
        zero = None
        for i, p in enumerate(src.demux(old)):
            if i < start:
                continue
            if i >= end:
                break
            if (
                p.pts is None
                or p.dts != p.pts
                or abs(float(p.pts * p.time_base) * fps - i) > 1.0e-4
            ):
                raise ValueError("Expected ordered constant-rate access units")
            if zero is None:
                if not p.is_keyframe:
                    raise ValueError("Excerpt must start at an IDR frame")
                zero = p.pts
            hashes.append(hashlib.sha256(bytes(p)).digest())
            p.pts -= zero
            p.dts -= zero
            p.stream = new
            dst.mux(p)
    if len(hashes) != end - start or list(packets(target)) != hashes:
        raise ValueError("The encoded video packets changed")
    with av.open(str(target)) as check:
        st = check.streams.video[0]
        st.codec_context.thread_count = 1
        pts = np.array([f.time for f in check.decode(st)])
        if len(pts) != len(hashes) or not np.allclose(
            pts, np.arange(len(pts)) / fps, atol=1e-6
        ):
            raise ValueError("Failed passage decode or frame timing")


if __name__ == "__main__":
    main()
