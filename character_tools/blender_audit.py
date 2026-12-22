"""Measure actual skinned vertices after a clean Blender re-import of each test GLB."""

from pathlib import Path

import bpy
import numpy as np

from stance_retarget.math3 import length, runs, unit
from stance_retarget.motion import SIDES


def empty():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.render.fps = 30
    scene.render.fps_base = 1.0
    return scene


def import_pair(path):
    before = set(bpy.context.scene.objects)
    status = bpy.ops.import_scene.gltf(
        filepath=str(Path(path).resolve()), merge_vertices=False
    )
    if "FINISHED" not in status:
        raise RuntimeError("Blender glTF import failed")
    added = set(bpy.context.scene.objects) - before
    (arm,) = [o for o in added if o.type == "ARMATURE"]
    (obj,) = [o for o in added if o.type == "MESH" and o.find_armature() == arm]
    return arm, obj


def audit(path, clip, report, subdivision=3):
    scene = empty()
    arm, obj = import_pair(path)
    action = arm.animation_data.action
    start, stop = action.frame_range
    if abs(start) > 0.001 or abs(stop - clip.time[-1] * scene.render.fps) > 0.005:
        raise ValueError(f"Wrong action range {start}..{stop}")
    n = len(obj.data.vertices)
    data = np.empty((n, 3), dtype=np.float32)

    def vertices():
        dg = bpy.context.evaluated_depsgraph_get()
        mesh = obj.evaluated_get(dg)
        mesh.data.vertices.foreach_get("co", data.ravel())
        world = np.asarray(mesh.matrix_world)
        return data @ world[:3, :3].T + world[:3, 3]

    # Identify the actual outsole vertices on the re-imported mesh at rest.
    arm.data.pose_position = "REST"
    bpy.context.view_layer.update()
    bind = vertices()
    patches = []
    for side in SIDES:
        foot, toe = [
            report["character"]["bones"][side + k]["name"] for k in ("Ankle", "Toe")
        ]
        idx = obj.vertex_groups[foot].index
        ids = np.array(
            [
                v.index
                for v in obj.data.vertices
                if any(g.group == idx and g.weight > 0.99 for g in v.groups)
            ]
        )
        head = lambda key: np.array(arm.matrix_world @ arm.data.bones[key].head_local)
        forward = unit((head(toe) - head(foot)) * [1, 1, 0])
        bottom = ids[bind[ids, 2] < bind[ids, 2].min() + 0.0001]
        depth = bind[bottom] @ forward
        patches.append(
            (
                ids,
                bottom[depth < depth.min() + 0.0001],
                bottom[depth > depth.max() - 0.0001],
            )
        )
    arm.data.pose_position = "POSE"
    bpy.context.view_layer.update()
    # Thirds of a frame deliberately avoid adaptive dyadic keys. Always use
    # the same sampling grid and the same support intervals for FK and IK.
    rate = subdivision * scene.render.fps
    nsteps = subdivision * (len(clip.time) - 1) + 1
    mask = np.zeros((nsteps, 4), bool)
    mask[::subdivision] = clip.contacts
    for k in range(1, subdivision):
        mask[k::subdivision] = clip.contacts[:-1] & clip.contacts[1:]
    xy = np.zeros((nsteps, 4, 2))
    z = np.zeros((nsteps, 2))
    for i in range(nsteps):
        scene.frame_set(i // subdivision, subframe=(i % subdivision) / subdivision)
        verts = vertices()
        if not np.isfinite(verts).all():
            raise ValueError("Non-finite animated vertices")
        for j, (ids, heel, toe) in enumerate(patches):
            z[i, j] = verts[ids, 2].min()
            for k, indices in enumerate((heel, toe)):
                xy[i, j * 2 + k] = verts[indices, :2].mean(0)

    def excursion(x, flags):
        distance = seconds = worst = 0.0
        for j in range(flags.shape[1]):
            for a, b in runs(flags[:, j]):
                if b - a < 2:
                    continue
                samples = x[a:b, j]
                distance += float(length(np.diff(samples, axis=0)).sum())
                seconds += float(b - a - 1) / rate
                worst = max(worst, float(length(samples - samples[0]).max()))
        return {
            "support_seconds": seconds,
            "slip_cm_s": 100 * distance / seconds if seconds else None,
            "max_excursion_mm": 1000 * worst if seconds else None,
        }

    flat = mask.reshape(nsteps, 2, 2).all(2)
    support = mask.reshape(nsteps, 2, 2).any(2)
    return {
        "blender": bpy.app.version_string,
        "action": action.name,
        "frame_range": [start, stop],
        "sample_rate_hz": rate,
        "samples": nsteps,
        "joints": len(arm.data.bones),
        "vertices": n,
        "multi_weight_vertices": sum(len(v.groups) > 1 for v in obj.data.vertices),
        "materials": len(obj.data.materials),
        "triangles": len(obj.data.loop_triangles),
        "bind_height_m": float(np.ptp(bind[:, 2])),
        "outsole_heel_toe": excursion(xy, mask),
        "flat_foot_centres": excursion(xy.reshape(nsteps, 2, 2, 2).mean(2), flat),
        "lowest_foot_vertex_mm": float(z.min() * 1000),
        "peak_stance_height_error_mm": float(np.max(abs(z[support])) * 1000),
    }
