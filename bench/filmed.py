"""An uncalibrated, rendered actor test. Generate ground truth separately from inference."""

import argparse
import json
from pathlib import Path
import numpy as np

from .synthetic import walk
from .benchmark import score
from stanceik.rig import make_rig
from stanceik.export import glb
from stanceik.solver import solve

DEMO = dict(yaw=60, duration=3.92, fps=30, period=1.07, stride=1.1)
CLIPS = {
    "side": dict(yaw=88, period=1.13, stride=1.14, rise=0.11),
    "toward": dict(yaw=15, period=1.2, stride=1.08, rise=0.084),
    "away": dict(yaw=-148, period=1.04, stride=1.02, rise=0.098),
    "diagonal": dict(yaw=-52, period=0.995, stride=1.06, rise=0.121),
    "rear": dict(yaw=121, period=1.24, stride=1.17, rise=0.092),
}


def reference(key):
    opts = DEMO if key == "walk" else dict(fps=30, duration=3.4, **CLIPS[key])
    _, ref = walk(**opts)
    eye = [2.03, 1.19, 6.91] if key == "walk" else [0, 1.23, 6.24]
    look = [1.94, 0.918, 1.03] if key == "walk" else [0.0, 0.93, 0.0]
    fwd = np.subtract(eye, look)
    fwd = fwd / np.linalg.norm(fwd)
    x = np.cross([0, 1, 0], fwd)
    x /= np.linalg.norm(x)
    ref["floor"] = np.array([x[1], np.cross(fwd, x)[1], fwd[1]])
    ref["focal"] = 270 / np.tan(np.deg2rad(29.5 / 2))
    return ref


def actor(key):
    ref = reference(key)
    n = len(ref["markers"])
    motion = dict(
        t=np.arange(n) / 30,
        fps=30,
        joints=ref["joints"],
        contacts=ref["markers"].reshape(n, 2, 2).any(axis=2),
    )
    rig = make_rig(motion)
    if key != "walk":
        center = rig.bones[0].position[-1].copy() * 0.5
        center[1] = 0.0
        rig.bones[0].position -= center
    return glb(rig, palette="ember")


def measure(key, track):
    ref = reference(key)
    assert len(track["frames"]) == len(ref["markers"])
    samples = {}
    for stage, flag in [("before", False), ("after", True)]:
        result = solve(track, stabilize=flag)
        samples[stage] = score(result, ref)
        samples[stage]["support_source"] = result["diagnostics"]["contact_evidence"]
    samples["frames"] = len(track["frames"])
    samples["detected"] = sum(bool(f["world"]) for f in track["frames"])
    return samples


def main():
    p = argparse.ArgumentParser()
    p.add_argument("step", choices=["actors", "infer", "evaluate"])
    p.add_argument("dir", type=Path)
    args = p.parse_args()
    d = args.dir
    if args.step == "actors":
        d.mkdir(exist_ok=True, parents=True)
        for key in ["walk", *CLIPS]:
            (d / (key + ".glb")).write_bytes(actor(key))
    elif args.step == "infer":
        from stanceik.detect import detect, save_track
        from stanceik.model_setup import DEFAULT_MODEL

        d.mkdir(exist_ok=True, parents=True)
        for key in ["walk", *CLIPS]:
            root = Path(__file__).resolve().parent
            base = (
                root.parent / "stanceik" / "viewer" / "demo"
                if key == "walk"
                else root / "videos"
            )
            save_track(
                detect(base / (key + ".mp4"), DEFAULT_MODEL), d / (key + ".json")
            )
    else:
        rows = {}
        for key in ["walk", *CLIPS]:
            scores = measure(key, json.loads((d / (key + ".json")).read_text()))
            rows[key] = scores
            print(
                key,
                scores["detected"],
                scores["frames"],
                [
                    (
                        k,
                        round(scores[k]["slip_cm_s"], 2),
                        round(scores[k]["forward_ratio"], 3),
                    )
                    for k in ["before", "after"]
                ],
            )
        (d / "measurements.json").write_text(
            json.dumps(rows, indent=2, allow_nan=False) + "\n"
        )


if __name__ == "__main__":
    main()
