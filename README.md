# StanceIK

[简体中文](README.zh-CN.md) · [Interactive Demo](https://nanhudev.github.io/stanceik/) · [Evaluation](docs/evaluation.md)

StanceIK is an original MIT-licensed contact-aware 3D motion solver that converts 33-point pose tracks or stationary-camera videos into foot-planted GLB and BVH animations.

[![StanceIK interactive demo showing our programmatically animated clothed athlete with actor video and synchronized GLB viewer](docs/walk.webp)](https://nanhudev.github.io/stanceik/)

Click the preview above to open the [public interactive demo](https://nanhudev.github.io/stanceik/). It pairs our own programmatically animated clothed athlete video with a synchronized Three.js GLB viewer so you can inspect contact intervals, root travel, and baseline comparisons directly in the browser.

## Quickstart

Clone the repository and install the video and local studio extras into a Python 3.12 virtual environment.

```bash
git clone https://github.com/nanhudev/stanceik.git
cd stanceik
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[video,studio]'
```

Run `stanceik setup` once if you want video pose extraction. This optional command performs a verified download of Google's public MediaPipe Pose Landmarker full float16 v1 model (about 9.4 MB), which is not redistributed in this repository.

```bash
stanceik setup
stanceik solve stanceik/viewer/demo/walk.mp4 -o result --cast
```

To process your own videos interactively on local loopback, launch the bundled studio server on port 7864.

```bash
stanceik studio --port 7864
```

Video input accepts MP4, MOV, AVI, MKV, or WebM files up to 512 MB and defaults to at most 900 sampled frames at up to 30 fps. Clips should use a stationary camera showing one full-body person.

### Standalone Track-Only Usage

If you already have compatible 33-point raw JSON tracks, install the lightweight core package without video or studio dependencies and solve directly.

```bash
python -m pip install -e .
stanceik solve stanceik/viewer/demo/track.json -o track-result
```

### CLI Options

| Flag | Purpose |
| --- | --- |
| `--focal-px` | Optional known camera focal length in pixels when parallax is weak |
| `--fps` | Target sampling and export frame rate (video default 30 fps, maximum 120 fps) |
| `--max-frames` | Maximum frames sampled from video (default 900) |

## Outputs

Every solve writes a new output directory containing both stabilized results and the unstabilized baseline.

| File | Description |
| --- | --- |
| `motion.glb` | glTF animation on an original parametric sports figure with 21 joints and one skinned mesh using rigid per-part weights |
| `motion.bvh` | BVH skeleton motion in meters resampled at the nominal target frame rate |
| `report.json` | Contact intervals, camera diagnostics, floor parameters, leg lengths, and frame coverage |
| `track.json` | Extracted or input 33-point pose track used by the solver |
| `before.glb` | Unstabilized baseline glTF animation for side-by-side inspection |
| `before.bvh` | Unstabilized baseline BVH animation in meters |
| `root.glb` | Root Path |
| `inplace.glb` | In Place |
| `game.json` | Root Path · Predicted Contact |
| `cycle.glb*` | Loop · Root Path |
| `loop.glb*` | Loop · In Place |
| `scout_*.glb, hauler_*.glb` | Rig · `--cast` |

`*` `game.json` → `stride != null`

### Rig · GLB

![Scout · Hauler](docs/rigs.png)

```bash
stanceik retarget result/motion.glb stanceik/characters/scout.glb -o scout-walk.glb
stanceik retarget result/motion.glb hero.glb -o hero-walk.glb
```

### Video × 2

```bash
stanceik solve cam1.mp4 --assist cam2.mp4 --calibration calibration.toml --camera-names 1 2 --offset-s 0 -o take --cast
```

## How the Solver Works

StanceIK reads paired 3D world landmarks and 2D source image coordinates alongside per-landmark confidence scores. Frames whose maximum world confidence stays at or below 0.035 are counted as unobserved or missing world frames, usable image frames are tracked separately, and landmarks that never exceed that threshold are listed as unobserved in `report.json` rather than treated as trusted observations.

Using confidence-weighted iteratively reweighted least squares, StanceIK fits one focal length across the clip and selects `perspective`, `weak_perspective`, or `world_only` camera mode. When hip-relative depth foreshortening leaves parallax ill-conditioned, the solver flags `uncertain_camera` and clamps the focal estimate unless `--focal-px` is supplied.

For each heel and toe marker, a two-state dynamic-programming pass detects stable contact intervals. Under a stationary camera, a planted foot stays nearly fixed in image pixels even when metric depth is ambiguous, so StanceIK switches to screen-space foot support whenever world depth contacts are sparse or camera parallax is uncertain.

A first ungrounded trajectory pass lets the solver estimate camera pitch and level a planar Y-up floor without assuming a horizontal camera. The stabilized pass then solves a contact-constrained root trajectory, preserves only the slow camera-supported depth trend when relying on image contacts, locks planted feet, and solves legs with fixed-length 2-bone analytical IK across the 21-joint rig.

The `before.glb` and `before.bvh` baseline runs on the exact same sequence with identical landmark smoothing, floor leveling, fixed bone lengths, and 2-bone IK, while omitting foot planting and contact-constrained root trajectory adjustment.

## Evaluation and Limits

Benchmark methodology and per-clip metrics live in [docs/evaluation.md](docs/evaluation.md), computed by `bench/benchmark.py`, `bench/filmed.py` from known support labels across all frames. Metrics are intentionally kept in that report rather than summarized here.

Results assume a stationary camera, a single full-body subject, and one flat floor plane. Heavy occlusion, rapid camera motion, severe monocular foreshortening, multi-person scenes, and hand or facial motion fall outside the current 21-joint solver scope.

## Credits and Licenses

StanceIK source code is released under the MIT License. Video extraction optionally downloads the [MediaPipe Pose Landmarker](https://ai.google.dev/edge/mediapipe/solutions/vision/pose_landmarker) model via `stanceik setup` and does not redistribute model weights. The video pipeline and browser viewer build on [PyAV](https://github.com/PyAV-Org/PyAV), [Three.js](https://threejs.org/), and [Lucide](https://lucide.dev/). Third-party attribution and license texts are provided in [stanceik/viewer/NOTICES.txt](stanceik/viewer/NOTICES.txt).
