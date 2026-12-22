# Gameplay Diagnostics (O3DE)

[简体中文](gameplay.zh-CN.md) · [README](https://github.com/nanhudev/stanceik/tree/v0.2.0) · [Evaluation](evaluation.md) · [Interactive Gallery](https://nanhudev.github.io/stanceik/)

This report records development diagnostics on 12 modified excerpts from a single third-person controller video by Benjamin Jillich / Open 3D Engine ([Motion Matching article](https://docs.o3de.org/blog/posts/blog-motionmatching/), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)). Original source URL, license URL, and expected `sha256` live in [bench/data/o3de.json](../bench/data/o3de.json). Attributed motion-only takes ship in `StanceIK-O3DE-v0.2.0.zip` on the [v0.2.0 release](https://github.com/nanhudev/stanceik/releases/tag/v0.2.0).

## Scope and Caveats

- **Sequence coverage.** First 1710 frames at 30 fps (57 s), split into 12 contiguous excerpts with 452 selected visual update frames and unknown contact states excluded.
- **Independent AI visual labels.** Visual annotations on the selected images were produced by an independent AI reviewer without seeing solver predictions, rather than human raters, force-plate capture, or metric ground truth.
- **Development tuning set only.** Developers used this single-source sequence during tuning, so these numbers are not a blind holdout benchmark, state-of-the-art claim, or commercial parity claim. Results vary across samples.
- **Combined mode change.** Enabling `--follow-camera` alters camera estimation and downstream stabilization together, so fixed vs follow is not a single-variable ablation. Residual foot slide remains present across contacts.

## Fixed vs Follow-Camera Metrics

| Confidence subset | Scored whole-foot obs | Contact F1 (fixed → follow) | Marker spans | Mean horizontal GLB speed (fixed → follow) |
| --- | --- | --- | --- | --- |
| Medium + high | 603 | 0.2190 → 0.8576 | 201 | 164.26 → 52.48 cm/s |
| High only | 314 | 0.2262 → 0.8971 | 72 | 166.65 → 20.78 cm/s |

Contact F1 is scored separately on whole-foot observations. Marker spans pair adjacent annotated updates where the same heel or toe was marked planted in both frames. Mean horizontal GLB speed equals total horizontal distance divided by span seconds, sampled at 90 Hz using the driver rig estimated scale and measured directly on those annotated spans without gating by the solver predicted contact mask.

## Rejected-Link Recovery and Fast Camera Spin

For rejected frame links only, follow-camera tracking runs a second pass on the source frames. That pass compares distant texture rays or floor gradients to estimate yaw, aligns projected floor appearance, and verifies fresh corners. Both the algorithm and these clip examples stay independent from optional research models.

As an example, O3DE clip 10 features a fast camera spin with full net reconstructed camera motion around 307 degrees in magnitude. The second pass recovers 23 failed links across that clip, and no eligible loop is produced.

## Godot 4.8 Cycle Check

Across the 12 motion-only takes, the 10 exported cycles ran in Godot 4.8 for 10 laps each (200 foot events total), reporting 0 seam error and max controller path error `< 0.10 mm` against exported animation data. This confirms export playback consistency without implying captured ground truth.

## Reproduce

Copy the `origin` URL from [bench/data/o3de.json](../bench/data/o3de.json) to obtain `original.mp4` and check its expected `sha256`. From the repository root with `.[video]` extras installed and `stanceik setup` complete, run with clean new output directories and filenames.

```bash
python -m bench.gameplay out --source original.mp4 --cast > scores.json
python -m bench.bundle original.mp4 out pack.zip
```
