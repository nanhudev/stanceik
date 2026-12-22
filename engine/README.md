# StanceIK Godot Locomotion Sandbox

[简体中文](README.zh-CN.md) · [Project README](https://github.com/nanhudev/stanceik/tree/v0.2.0) · [Interactive Gallery](https://nanhudev.github.io/stanceik/)

This standalone Godot sandbox previews stance-aware locomotion on original characters using its own built-in rendered walk clip, with no external footage included.

## Run in Godot 4.8

Open `engine/project.godot` in Godot 4.8 and run the project.

## Controls

| Input | Action |
| --- | --- |
| `WASD`, arrow keys, gamepad, or virtual joystick | Move |
| `Shift` | Boost |
| `Tab` | Switch character |
| `C` | Switch camera |
| `F` | Toggle diagnostics |
| `B` | Toggle foot planting |
| `T` | Toggle trails |
| `R` | Reset |
| `Space` | Pause |
| `M` | Toggle sound |

## Drop-In Loops

Drop a generated `loop.glb` into the desktop window to preview your own StanceIK cycle. For retargeted rigs, use the matching JSON alongside the clip.

## Verification Limits

Headless integration checks verify scene loading and core locomotion paths, and do not guarantee physical controller, audio, or hardware device behavior across all environments.
