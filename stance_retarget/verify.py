"""Measure the exported skin's joint transforms, independently of IK state."""

from __future__ import annotations
import numpy as np

from .gltf import Graph, rigid
from .math3 import I, length, mv, qmatrix, runs, slerp
from .motion import SIDES


def metrics(time, contacts, tracks, rig):
    elapsed = 0.0
    distance = 0.0
    worst = 0.0
    intervals = []
    sole_min = []
    hover = []
    for index, s in enumerate(SIDES):
        ankle, rot = tracks[s]
        shoe = rig.shoes[s]
        contact = contacts[:, 2 * index : 2 * index + 2]
        sole = ankle[:, 1] - shoe.clearance(rot)
        sole_min.append(float(sole.min()))
        hover.extend(sole[contact.any(1)].tolist())
        markers = ankle[:, None] + np.einsum("tij,kj->tki", rot, shoe.markers)
        planar = markers[:, :, [0, 2]]
        for j in range(2):
            for a, b in runs(contact[:, j]):
                if b - a <= 1:
                    continue
                points = planar[a:b, j]
                duration = float(time[b - 1] - time[a])
                slip = float(length(np.diff(points, axis=0)).sum())
                drift = float(length(points - points[0]).max())
                elapsed += duration
                distance += slip
                worst = max(worst, drift)
                intervals.append(drift * 1000)
    return {
        "support_marker_seconds": elapsed,
        "intervals": len(intervals),
        "slip_cm_s": distance * 100 / elapsed if elapsed > 0 else None,
        "maximum_marker_excursion_mm": worst * 1000 if intervals else None,
        "lowest_sole_mm": min(sole_min) * 1000,
        "peak_stance_height_error_mm": max(map(abs, hover)) * 1000 if hover else None,
    }


def oversample(a, rot=False):
    result = np.empty((len(a) * 2 - 1, *a.shape[1:]), float)
    result[::2] = a
    result[1::2] = slerp(a[:-1], a[1:], 0.5) if rot else (a[1:] + a[:-1]) * 0.5
    return result


def readback(asset, rig, clip, pose, travel, in_place, original):
    graph = Graph.read(asset.doc)
    anim = asset.doc["animations"][-1]
    channels = {}
    jumps = {}
    min_dot = 1.0
    norm_error = 0.0
    knee_steps = []
    knee_speeds = []
    base_ix = np.searchsorted(clip.time, original.time)
    if not np.array_equal(clip.time[base_ix], original.time):
        raise ValueError("Adaptive subdivision removed a source key")
    for ch in anim["channels"]:
        target = ch["target"]
        i = target["node"]
        path = target["path"]
        sampler = anim["samplers"][ch["sampler"]]
        t = asset.array(sampler["input"]).ravel().astype(float)
        y = asset.array(sampler["output"]).astype(float)
        if not np.array_equal(t, clip.time.astype("f4")) or len(y) != len(t):
            raise ValueError("Exported sample times changed")
        if path == "rotation":
            norm_error = max(norm_error, float(np.abs(length(y) - 1).max()))
            q = y / length(y)[:, None]
            v = float((q[1:] * q[:-1]).sum(1).min())
            min_dot = min(min_dot, v)
            jumps[graph.name(i)] = float(np.degrees(2 * np.arccos(np.clip(v, -1, 1))))
            if i in (rig.idx["LeftKnee"], rig.idx["RightKnee"]):
                coarse = q[base_ix]
                dots = (coarse[1:] * coarse[:-1]).sum(1)
                knee_steps.append(
                    float(np.degrees(2 * np.arccos(np.clip(abs(dots), 0.0, 1.0))).max())
                )
                steps = np.degrees(
                    2 * np.arccos(np.clip((q[1:] * q[:-1]).sum(1), -1.0, 1.0))
                )
                knee_speeds.append(float((steps / np.diff(t)).max()))
            channels[i, path] = qmatrix(oversample(y, True))
        else:
            channels[i, path] = oversample(y)
    if norm_error > 2e-5 or min_dot < -1e-5:
        raise ValueError("Invalid exported quaternion keys")
    # Rebuild the hierarchy from the stored channels and unchanged helper nodes.
    matrices = {-1: I}
    positions = {-1: np.zeros(3)}
    for i in graph.order:
        if i not in rig.relevant:
            continue
        parent = graph.parent[i]
        rest = graph.local[i]
        local = channels.get((i, "translation"), rest[:3, 3])
        positions[i] = positions[parent] + mv(matrices[parent], local)
        rot = channels.get((i, "rotation"))
        matrices[i] = matrices[parent] @ (
            rest[:3, :3] if rot is None else rot * rigid(rest)[1]
        )

    def position(name):
        raw = positions[rig.idx[name]]
        return np.einsum(
            "ni,ij->nj",
            raw + (oversample(travel) if in_place else 0.0) - rig.origin,
            rig.basis,
        )

    hip = position("Hips")
    error = float(length(hip[::2] - pose.root).max())
    bone_error = 0.0
    tracks = {}
    for s in SIDES:
        leg = np.stack([position(s + k) for k in ("Hip", "Knee", "Ankle")], axis=1)
        bone_error = max(
            bone_error, float(np.max(abs(length(np.diff(leg, axis=1)) - rig.legs[s])))
        )
        j = rig.idx[s + "Ankle"]
        r = matrices[j] / rigid(graph.world[j])[1]
        rot = rig.basis.T @ r @ rig.world_rot[j].T @ rig.basis @ rig.shoes[s].frame
        ankle = leg[:, 2]
        error = max(error, float(length(ankle[::2] - pose.tracks[s][0]).max()))
        tracks[s] = (ankle, rot)
    if error > max(2e-4, rig.span * 0.0005) or bone_error > max(
        2e-4, rig.span * 0.0005
    ):
        raise ValueError(
            f"Export FK mismatch: endpoints {error:.6g} m, bones {bone_error:.6g} m"
        )
    mid = np.zeros((len(clip.time) * 2 - 1, 4), bool)
    mid[::2] = clip.contacts
    mid[1::2] = clip.contacts[:-1] & clip.contacts[1:]

    def at_keys(indices):
        return {s: (a[2 * indices], r[2 * indices]) for s, (a, r) in tracks.items()}

    return {
        "source_grid": metrics(original.time, original.contacts, at_keys(base_ix), rig),
        "peak_source_grid_knee_step_deg": max(knee_steps),
        "peak_baked_knee_speed_deg_s": max(knee_speeds),
        "keyframes": metrics(
            t, clip.contacts, {s: (a[::2], r[::2]) for s, (a, r) in tracks.items()}, rig
        ),
        "including_half_frames": metrics(oversample(t), mid, tracks, rig),
        "max_endpoint_error_mm": error * 1000,
        "max_leg_length_error_mm": bone_error * 1000,
        "hip_displacement_m": float(length((hip[-1] - hip[0])[[0, 2]])),
        "max_quaternion_norm_error": norm_error,
        "min_adjacent_quaternion_dot": min_dot,
        "peak_local_step_degrees": jumps,
        "channels": len(channels),
    }
