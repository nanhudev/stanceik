# StanceIK

[简体中文](README.zh-CN.md) · [Interactive Gallery](https://nanhudev.github.io/stanceik/) · [Gameplay Diagnostics](docs/gameplay.md) · [Evaluation](docs/evaluation.md) · [Godot Sandbox](engine/README.md) · [v0.2.0 Release](https://github.com/nanhudev/stanceik/releases/tag/v0.2.0) · [StanceIK Web Arena](engine/browser/README.md)

StanceIK is an MIT-licensed contact-aware 3D motion solver. Version 0.2.0 extracts single-performer GLB and BVH clips from third-person controller footage with a tracking camera, filmed video, or 33-point pose tracks. Standard GLB and BVH outputs load straight into Blender or game engines through regular import with no Blender plugin required.

[![StanceIK preview showing an animated stylized robot on the left, inset O3DE footage on the right, and a foot-contacts timeline along the bottom](docs/gameplay.webp)](https://nanhudev.github.io/stanceik/)

[Benjamin Jillich / Open 3D Engine](https://docs.o3de.org/blog/posts/blog-motionmatching/) · [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) · [StanceIK](https://github.com/nanhudev/stanceik/blob/main/docs/gameplay.md)

The [public static gallery](https://nanhudev.github.io/stanceik/) plays precomputed takes in the browser for three Open 3D Engine clips (06, 08, 10) plus the built-in rendered walk with reference support. Scrub frames, compare fixed-camera against follow-camera solves, inspect floor paths and foot-plant timelines, and review Scout and Hauler retargets. Run the local Python Studio to process your own files.

Play the [Godot 4.8 Web arena](https://nanhudev.github.io/stanceik/play/?clip=06&actor=scout) in a WebGL2 browser using WASD or touch joystick, Shift boost, Tab to switch avatar, C for overhead view, and 6 markers (O3DE 06/08 follow camera and built-in original walk).

## Quickstart

Install the video and studio extras in a Python 3.12 virtual environment.

```bash
git clone https://github.com/nanhudev/stanceik.git
cd stanceik
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[video,studio]'
```

Run `stanceik setup` once before solving video. It verifies and downloads Google MediaPipe Pose Landmarker full float16 v1 (about 9.4 MB), which is omitted from this repository.

```bash
stanceik setup
stanceik solve play.mp4 --follow-camera --cast -o take
```

Add `--focal-px FX` when pixel focal length is known. Fixed-camera view is the CLI default (`stanceik solve stanceik/viewer/demo/walk.mp4 -o result --cast`). Re-solving a `track.json` that retains floor observations also requires `--follow-camera`.

Start the local loopback Studio UI to inspect and solve your own footage.

```bash
stanceik studio --port 7864
```

Studio automatically tries camera tracking on single-video inputs unless unchecked. Video input accepts MP4, MOV, AVI, MKV, or WebM files up to 512 MB, defaulting to 900 frames at up to 30 fps (`--fps` up to 120, `--max-frames`).

For existing 33-point raw JSON tracks, install the lightweight core package and solve without video pixels or a learned model.

```bash
python -m pip install -e .
stanceik solve stanceik/viewer/demo/track.json -o track-result
```

## Release Assets (v0.2.0)

The [v0.2.0 release](https://github.com/nanhudev/stanceik/releases/tag/v0.2.0) ships four assets.

- `StanceIK-O3DE-v0.2.0.zip` contains 12 motion-only takes (including 10 cycles), attribution, score data, and a Godot stride checker, with no source video.
- `StanceIK-Godot-v0.2.0.zip` contains the standalone playable Godot 4.8 locomotion sandbox with three original rigs and its built-in rendered walk, with no external gameplay clips. See [engine/README.md](engine/README.md) for controls and loop preview.
- `stanceik-0.2.0-py3-none-any.whl` provides the installable Python wheel for v0.2.0.
- `SHA256SUMS` provides SHA-256 checksums for verifying the release files.

## Outputs, Retargeting, and Modes

Each solve writes to a new output directory.

| File | Description |
| --- | --- |
| `motion.glb`, `motion.bvh` | Stabilized 21-joint parametric figure (BVH in meters) |
| `before.glb`, `before.bvh` | Unstabilized baseline with matching smoothing, leveling, bone lengths, and 2-bone IK |
| `report.json` | Contacts, floor fit, leg lengths, coverage, plus `follow_camera.applied` and `reason` |
| `track.json` | 33-point track and retained floor observations from video |
| `root.glb`, `inplace.glb`, `game.json` | Root-path clip, in-place clip, and predicted contact metadata |
| `cycle.glb`, `loop.glb` | Loopable clips written when `game.json` has `stride != null` |
| `scout_*.glb`, `hauler_*.glb` | Scout and Hauler retargets (`--cast`) |

![Scout and Hauler rigs](docs/rigs.png)

```bash
stanceik retarget take/motion.glb stanceik/characters/scout.glb -o scout-walk.glb
stanceik retarget take/motion.glb hero.glb -o hero-walk.glb
```

Support for external rigs is constrained. Bring `motion.glb`, `motion.bvh`, or retargeted GLB clips into Blender via regular GLB or BVH import with no Blender plugin needed.

For paired time-aligned cameras, `--assist` runs as an independent mode using TOML or JSON calibration (`--camera-names` applies to TOML), or motion-only orientation assist when no calibration file is supplied.

```bash
stanceik solve cam1.mp4 --assist cam2.mp4 --calibration calibration.toml --camera-names 1 2 --offset-s 0 -o paired-take --cast
```

Do not combine `--assist` with `--follow-camera`. The `--prior` option is an explicit optional experiment requiring a user-supplied file, and no trained weights are bundled or promised.

## Solver Notes and Limits

The solver runs paired left/right tracking before smoothing, fits focal length and planar Y-up leveling, handles held frames with an optional opening retry, builds a body-angle path that allows backpedaling, solves stance-aware root, knee, and foot pivots via 2-bone analytical IK, and exports sparse GLB leg keys to tame between-frame interpolation.

Follow-camera assumes one visible upright subject, textured planar ground, and constant lens focal length and pitch. On rejected frame links only, a second pass on the source frames compares distant texture rays or floor gradients for yaw, aligns projected floor appearance, and verifies fresh corners. This recovery pass stays independent from optional research models. When tracking still fails, the solver falls back to static view and writes `follow_camera.applied` and `reason` in `report.json`.

See [docs/gameplay.md](docs/gameplay.md) for single-source O3DE development diagnostics (including fast camera spin O3DE clip 10, where full net reconstructed camera motion reaches about 307 degrees in magnitude with 23 failed links recovered and no eligible loop) and [docs/evaluation.md](docs/evaluation.md) for stationary benchmarks (`bench/benchmark.py`, `bench/filmed.py`). Results vary across samples, and outputs are motion estimates carrying no ground-truth guarantee. Limits include uncertain scale, residual slide, unresolved occlusions, scene cuts, rolling cameras, crowds, low-texture or non-planar ground, lens or pitch shifts, constrained alternate rig support, and no hand or facial animation.

## Credits and Licenses

MIT-licensed source code with no redistributed weights. Optional video extraction downloads [MediaPipe Pose Landmarker](https://ai.google.dev/edge/mediapipe/solutions/vision/pose_landmarker) via `stanceik setup`. Built with [PyAV](https://github.com/PyAV-Org/PyAV), [Three.js](https://threejs.org/), and [Lucide](https://lucide.dev/). Third-party notices live in [stanceik/viewer/NOTICES.txt](stanceik/viewer/NOTICES.txt).
