# StanceIK · Evaluation Notes

[README](../README.md) · [简体中文](../README.zh-CN.md) · [Three.js](https://nanhudev.github.io/stanceik/)

Synthetic benchmark clips only, not real-human capture validation.

## Rendered Input · Reference Contact

Source is an original rendered avatar processed via MediaPipe, not live-action footage.

Actual horizontal speed during matched contact, computed with reference labels for the demo and predicted labels for uploads.

| Clip | Frame | Before (Baseline) (cm/s) | After (StanceIK) (cm/s) | Root Travel (m) | Reference (m) | Root RMSE (cm) | F1 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| [walk](../stanceik/viewer/demo/walk.mp4) | 118/118 | 56.77 | 3.71 | 4.06 | 4.04 | 8.39 | 0.972 |
| [side](../bench/videos/side.mp4) | 102/102 | 51.65 | 0.74 | 3.33 | 3.39 | 7.27 | 0.980 |
| [toward](../bench/videos/toward.mp4) | 102/102 | 71.73 | 1.81 | 2.96 | 3.01 | 6.83 | 0.953 |
| [away](../bench/videos/away.mp4) | 102/102 | 68.92 | 0.00 | 3.32 | 3.28 | 7.64 | 0.961 |
| [diagonal](../bench/videos/diagonal.mp4) | 102/102 | 63.35 | 2.02 | 3.57 | 3.58 | 5.84 | 0.976 |
| [rear](../bench/videos/rear.mp4) | 102/102 | 63.26 | 0.00 | 3.14 | 3.15 | 6.24 | 0.988 |

[filmed.json](filmed.json) · [bench/filmed.py](../bench/filmed.py) · [bench/benchmark.py](../bench/benchmark.py)

## Synthetic · Reference Contact

|  | n | Before (Baseline) (cm/s) | After (StanceIK) (cm/s) | F1 | median_abs_travel_error_pct |
| --- | --- | --- | --- | --- | --- |
| noisy_perspective | 4 | 26.14 | 1.25 | 0.977 | 0.57 |
| held_out_perspective | 16 | 25.86 | 1.06 | 0.971 | 0.31 |

[benchmark.json](benchmark.json) · [bench/synthetic.py](../bench/synthetic.py)

## Blender · Predicted Contact

![Scout · Hauler](rigs.png)

| Rig | Hz | FK · Contact Slip (cm/s) | IK · Contact Slip (cm/s) | IK · max_excursion_mm |
| --- | --- | --- | --- | --- |
| scout | 90 | 6.81 | 0.26 | 0.137 |
| hauler | 90 | 11.79 | 0.24 | 0.135 |

[rigs.json](rigs.json) · [Blender](../character_tools/blender_audit.py) · [IK](../stance_retarget/solve.py)

## Godot 4.8 · Loop

| Clip | laps | steps | travel_m | seam_m | trajectory_error_m |
| --- | --- | --- | --- | --- | --- |
| away | 10 | 20 | 10.16 | 0 | 0.0000278 |
| diagonal | 10 | 20 | 10.55 | 0 | 0.0000368 |
| rear | 10 | 20 | 11.43 | 0 | 0.0000310 |
| side | 10 | 20 | 10.94 | 0 | 0.0000477 |
| toward | 10 | 20 | 11.11 | 0 | 0.0000229 |
| walk | 10 | 20 | 11.06 | 0 | 0.0000163 |

[godot.json](godot.json) · [stride.gd](../godot/stride.gd) · [verify.gd](../godot/verify.gd)

## Reproduction

```bash
python -m pip install -e '.[test,video,studio]'
stanceik setup
python -m pytest -q
python -m bench.benchmark
python -m bench.filmed infer benchmark-output
python -m bench.filmed evaluate benchmark-output
python character_tools/retarget.py --self-test benchmark-output/rigs
npm ci
npm run build
npm test
for name in walk side toward away rear diagonal; do
  stanceik solve "benchmark-output/$name.json" -o "benchmark-output/engine/$name"
done
godot --headless --path godot --script res://verify.gd -- "$PWD"/benchmark-output/engine/*
```
