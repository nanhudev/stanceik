"""Retarget StanceIK motion to a skinned humanoid. NumPy is the only Python dependency."""

from __future__ import annotations
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import numpy as np

from .blend import target_asset
from .gltf import Asset, Graph
from .motion import load_clip, MARKERS
from .rig import Character, candidates
from .math3 import runs
from .solve import solve, channels
from .verify import metrics, readback
from .subframes import refine


def inspect_target(target, *, armature=None, skin=None):
    a = target_asset(target, armature)
    g = Graph.read(a.doc)
    rows = [
        {"node": j, "name": g.name(j), "parent": g.parent[j]}
        for j in candidates(a, g, skin)
    ]
    result = {"nodes": rows}
    try:
        result["automatic"] = Character(a, skin=skin).describe()
    except ValueError as exc:
        result["mapping_error"] = str(exc)
    return result


def retarget(
    source,
    target,
    output,
    *,
    mapping=None,
    contacts="auto",
    fps=None,
    take=None,
    name="StanceIK",
    stride=1.0,
    floor=0.0,
    in_place=None,
    root_node=None,
    armature=None,
    skin=None,
    use_ik=True,
    keep=False,
    force=False,
    tolerance_mm=0.15,
):
    """Write one GLB and its JSON measurement sidecar. Return the same report."""
    dest = Path(output).resolve()
    if dest.suffix.lower() != ".glb":
        raise ValueError("Use a .glb output filename")
    sidecar = dest.with_suffix(".json")
    for path in (dest, sidecar):
        if any(
            path == Path(p).resolve()
            for p in (source, target, contacts, mapping)
            if isinstance(p, (str, Path))
        ):
            raise ValueError("Cannot overwrite an input file")
        if path.exists() and not force:
            raise FileExistsError(
                f"{path} exists, choose another output or pass --force"
            )
    clip = load_clip(source, contacts=contacts, fps=fps, take=take)
    if in_place is None:
        in_place = clip.in_place and root_node is None
    if not np.isfinite(floor):
        raise ValueError("Ground height must be finite")
    a = target_asset(target, armature)
    rig = Character(a, mapping, skin, float(floor))
    base, pose = solve(clip, rig, stride=stride, use_ik=use_ik)
    original = clip
    if use_ik:
        clip, pose = refine(clip, rig, pose, tolerance_mm)
    keys, travel = channels(
        rig,
        pose,
        in_place=in_place,
        root_node=root_node,
        cycle_time=clip.time if clip.looping else None,
    )
    nbytes = len(a.blob)
    initial = hashlib.sha256(a.blob).digest()
    a.animate(clip.time, keys, name, keep)
    delta = (travel[-1] - travel[0]).tolist()
    events = []
    for i, side in enumerate(("Left", "Right")):
        flags = original.contacts[:, 2 * i : 2 * i + 2].any(1)
        events.extend(
            {"time_s": float(original.time[start]), "foot": side}
            for start, _ in runs(flags)
            if start or (clip.looping and not flags[-2])
        )
    extras = {
        "loop": clip.looping,
        "in_place": bool(in_place),
        "duration_s": float(clip.time[-1]),
        "displacement_m": delta,
        "step_events": sorted(events, key=lambda event: event["time_s"]),
        "hips_bone": rig.graph.name(rig.idx["Hips"]),
        "root_bone": root_node,
    }
    a.doc["animations"][-1]["extras"] = extras
    dest.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".retarget-", dir=dest.parent) as tmp:
        glb = Path(tmp) / "result.glb"
        glb.write_bytes(a.as_glb())
        baked = Asset.read(glb)
        if hashlib.sha256(memoryview(baked.blob)[:nbytes]).digest() != initial:
            raise ValueError("Target vertex, skin or texture buffers changed")
        check = readback(baked, rig, clip, pose, travel, in_place, original)
        warnings = []
        if not original.contacts.any():
            warnings.append("No support detected. No stance anchors were available.")
        if clip.support_source == "inferred_invalid_sidecar":
            warnings.append(
                "Ignored invalid adjacent contact report. Used inferred support."
            )
        if clip.trajectory == "estimated_linear_velocity":
            warnings.append(
                "In-place source has no matching root track. Used mean travel velocity."
            )
        if any(s.method != "weighted_skin" for s in rig.shoes.values()):
            warnings.append(
                "Could not measure both soles from the skin. Estimated missing sole geometry."
            )
        if any(pose.diagnostics.get("unreachable_support_frames", {}).values()):
            warnings.append(
                "Some support targets were out of reach. Check stride or mapping."
            )
        if use_ik and check["including_half_frames"]["lowest_sole_mm"] < -max(
            1.0, 2 * tolerance_mm
        ):
            warnings.append(
                "Midpoint check found residual foot penetration. Inspect the exported animation."
            )
        report = {
            "format": "stance-retarget/1",
            "clip": name,
            "source": Path(source).name,
            "target": Path(target).name,
            "output": dest.name,
            "sha256": hashlib.sha256(glb.read_bytes()).hexdigest(),
            "source_frames": len(original.time),
            "frames": len(clip.time),
            "duration_s": float(clip.time[-1]),
            "ik": bool(use_ik),
            "contact_source": clip.support_source,
            "floor": float(floor),
            "trajectory_source": clip.trajectory,
            "game": extras,
            "warnings": warnings,
            "metrics_space": "world_with_extracted_motion" if in_place else "world",
            "time_s": clip.time.tolist(),
            "contact_intervals": {
                key: [[int(x), int(y)] for x, y in runs(clip.contacts[:, i])]
                for i, key in enumerate(MARKERS)
            },
            "motion_mode": "in_place"
            if in_place
            else "separate_root"
            if root_node is not None
            else "hips",
            "character": rig.describe(),
            "solve": pose.diagnostics,
            "original_buffer_prefix_preserved": True,
            "proportional_fk": metrics(
                original.time, original.contacts, base.tracks, rig
            ),
            "export": check,
        }
        if in_place:
            report["extracted_world_motion"] = {"translation": travel.tolist()}
        payload = Path(tmp) / "result.json"
        payload.write_text(
            json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8"
        )
        glb.replace(dest)
        payload.replace(sidecar)
    return report
