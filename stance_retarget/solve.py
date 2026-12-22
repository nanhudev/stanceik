"""World-space swing transfer and a constrained two-link leg solution."""

from __future__ import annotations
from dataclasses import dataclass
import numpy as np

from .math3 import (
    I,
    X,
    Y,
    Z,
    align,
    axis_rotation,
    dot,
    length,
    mv,
    quats,
    runs,
    smooth,
    transpose,
    unit,
)
from .motion import SIDES


@dataclass
class Pose:
    root: np.ndarray
    deltas: dict
    tracks: dict
    diagnostics: dict


def reaches(rig, side):
    r = rig.rest
    return (r[side + "Knee"] - r[side + "Hip"], r[side + "Ankle"] - r[side + "Knee"])


def fk(clip, rig, stride):
    """Unconstrained retargeting, also the baseline for contact measurements."""
    scale = rig.span / clip.span
    R = clip.rotations
    root = clip.points["Hips"].copy()
    src_height = np.mean(
        [
            clip.leg(s) - clip.offsets[s + "Heel"][1] - clip.offsets[s + "Hip"][1]
            for s in SIDES
        ]
    )
    root[:, 1] = rig.height + scale * (root[:, 1] - clip.ground - src_height)
    root[:, [0, 2]] = (root[:, [0, 2]] - root[:1, [0, 2]]) * (scale * stride)
    deltas = {
        k: R[k] for k in ("Hips", "Spine", "Chest", "Neck", "Head") if k in rig.idx
    }
    tracks = {}
    for side, sign in zip(SIDES, (1.0, -1.0)):
        for name, child in [("Shoulder", "Elbow"), ("Elbow", "Wrist")]:
            direction = rig.rest[side + child] - rig.rest[side + name]
            deltas[side + name] = R[side + name] @ align(direction, sign * X)
        deltas[side + "Wrist"] = (
            R[side + "Wrist"] @ transpose(R[side + "Elbow"]) @ deltas[side + "Elbow"]
        )
        a, b = reaches(rig, side)
        thigh, calf = side + "Hip", side + "Knee"
        deltas[thigh] = R[thigh] @ align(a, -Y)
        deltas[calf] = R[calf] @ align(b, -Y)
        ankle = (
            root
            + mv(R["Hips"], rig.rest[thigh])
            + mv(deltas[thigh], a)
            + mv(deltas[calf], b)
        )
        sole = R[side + "Ankle"]
        deltas[side + "Ankle"] = sole @ rig.shoes[side].frame.T
        tracks[side] = (ankle, sole)
    return Pose(root, deltas, tracks, {"leg_scale": scale, "stride_multiplier": stride})


def faded(time, mask, duration=0.11):
    """Two-sided, time-based contact blend, with no frame-rate assumptions."""
    ids = np.flatnonzero(mask)
    n = len(time)
    if not len(ids):
        return np.arange(n), np.arange(n), np.zeros(n), np.zeros(n)
    x = np.searchsorted(ids, np.arange(n))
    prev = ids[np.maximum(x - 1, 0)]
    after = ids[np.minimum(x, len(ids) - 1)]
    left = smooth(1.0 - np.abs(time - time[prev]) / duration) * (prev <= np.arange(n))
    right = smooth(1.0 - np.abs(time - time[after]) / duration) * (
        after >= np.arange(n)
    )
    left[mask] = 0.0
    right[mask] = 1.0
    total = np.maximum(1.0, left + right)
    return prev, after, left / total, right / total


def release(time, blocked, duration):
    """Cubic acceleration out of a flat sole before the foot rocks on a pivot."""
    ids = time[blocked]
    if not len(ids):
        return np.ones_like(time)
    j = np.searchsorted(ids, time)
    dist = np.minimum(
        np.abs(time - ids[np.maximum(j - 1, 0)]),
        np.abs(time - ids[np.minimum(j, len(ids) - 1)]),
    )
    t = np.minimum(1.0, dist / duration)
    return t**3 * (10.0 - 15.0 * t + 6.0 * t * t)


def planted_rotations(time, rot, mask, pitch_scale):
    # A flat stance fixes heading. A single toe or heel may rock and pivot.
    if not mask.any():
        return rot.copy()
    flat = mask.all(1)
    heading = np.unwrap(np.arctan2(rot[:, 0, 2], rot[:, 2, 2]))
    fixed = heading.copy()
    for i, j in runs(flat):
        fixed[i:j] = np.median(heading[i:j])
    i, j, w, v = faded(time, flat, 0.095)
    shift = fixed - heading
    yaw = heading + w * shift[i] + v * shift[j]
    pitch = -np.arcsin(np.clip(rot[:, 1, 2], -1.0, 1.0))
    # Long boots amplify a copied pitch into a large knee flexion. Transfer
    # proportional toe lift and ease away from each blocking contact. Both
    # constraints are exactly zero when the entire sole is planted.
    pitch = np.arcsin(np.sin(pitch) * pitch_scale)
    pitch = np.maximum(0.0, pitch) * release(time, mask[:, 0], 0.154) + np.minimum(
        0.0, pitch
    ) * release(time, mask[:, 1], 0.108)
    target = axis_rotation(1, yaw) @ axis_rotation(0, pitch)
    # Retain swing-phase roll. Extend the pitch correction through the full
    # swing to prevent a second jump immediately after toe-off.
    i, j, w, v = faded(time, mask.any(1), 0.115)
    blend = np.minimum(w + v, 1.0)
    return target @ axis_rotation(
        2, np.arctan2(rot[:, 1, 0], rot[:, 1, 1]) * (1.0 - blend)
    )


def lock(time, raw, rotation, markers, contact):
    # Solve one horizontal ankle origin per connected support event. Between
    # frames, rotate about the marker shared by both samples, including switches.
    result = raw.copy()
    active = contact.any(1)
    shared = contact[1:] & contact[:-1]
    link = shared.any(1)
    for i in np.flatnonzero(active & ~np.r_[False, link]):
        j = i + 1
        while j < len(time) and link[j - 1]:
            j += 1
        movement = np.zeros((j - i, 3))
        which = shared[i : j - 1, 1].astype(int)
        movement[1:] = np.cumsum(
            mv(rotation[i : j - 1] - rotation[i + 1 : j], markers[which]), axis=0
        )
        anchor = np.median(raw[i:j] - movement, axis=0)
        result[i:j] = anchor + movement
    correction = result - raw
    i, j, w, v = faded(time, active)
    return raw + correction[i] * w[:, None] + correction[j] * v[:, None]


def targets(clip, rig, base):
    tracks = {}
    for ix, s in enumerate(SIDES):
        mask = clip.contacts[:, ix * 2 : ix * 2 + 2]
        shoe = rig.shoes[s]
        ratio = rig.legs[s].sum() / clip.leg(s)
        lever = abs(clip.offsets[s + "Toe"][2]) * ratio
        factor = np.clip(lever / max(abs(shoe.markers[1, 2]), 1e-7), 0.42, 1.0)
        sole = planted_rotations(clip.time, clip.rotations[s + "Ankle"], mask, factor)
        hip = base.root + mv(base.deltas["Hips"], rig.rest[s + "Hip"])
        raw = hip + ratio * (clip.points[s + "Ankle"] - clip.points[s + "Hip"])
        ankle = lock(clip.time, raw, sole, shoe.markers, mask)
        air = (
            np.minimum(clip.points[s + "Toe"][:, 1], clip.points[s + "Heel"][:, 1])
            - clip.ground
        )
        ankle[:, 1] = shoe.clearance(sole) + np.where(
            mask.any(1), 0.0, np.maximum(air, 0.0) * ratio
        )
        tracks[s] = (ankle, sole)
    return tracks


def pelvis(clip, rig, base, tracks):
    root = base.root.copy()
    supports = clip.contacts.reshape(len(clip.time), 2, 2).any(2)
    centers = np.stack(
        [tracks[s][0] - mv(base.deltas["Hips"], rig.rest[s + "Hip"]) for s in SIDES], 1
    )
    reach = np.array([rig.legs[s].sum() for s in SIDES]) * 0.996
    # Remove contact-switch impulses in the source height before clamping
    # against the two reachable leg spheres. Preserve flight dynamics.
    times = clip.time
    for k in np.flatnonzero(supports.any(1)):
        a, b = np.searchsorted(times, [times[k] - 0.115, times[k] + 0.115])
        w = np.exp(-0.5 * ((times[k] - times[a:b]) / 0.035) ** 2)
        root[k, 1] = np.average(base.root[a:b, 1], weights=w)
    # For discontinuous or oversized strides, translate toward a reachable
    # horizontal intersection first. Never stretch a skinning joint.
    for _ in range(5):
        for k in (0, 1):
            vec = root[:, [0, 2]] - centers[:, k][:, [0, 2]]
            frac = np.maximum(
                0.0, 1.0 - 0.972 * reach[k] / np.maximum(length(vec), 1e-10)
            )
            root[:, [0, 2]] -= vec * (frac * supports[:, k])[:, None]
    planar = ((root[:, None, [0, 2]] - centers[:, :, [0, 2]]) ** 2).sum(2)
    cap = centers[:, :, 1] + np.sqrt(np.maximum(0.0, reach**2 - planar))
    required = np.maximum(root[:, 1:2] - cap, 0.0)
    required = np.minimum(required, np.where(supports, 0.26, 0.047) * rig.span)
    need = required.max(1)
    # Smooth upper envelope of the required lowering. It remains feasible
    # at heel strike while removing single-frame jumps in the pelvis path.
    t = clip.time
    lowering = np.empty_like(need)
    for k, stamp in enumerate(t):
        a, b = np.searchsorted(t, [stamp - 0.18, stamp + 0.18])
        weights = np.exp(-0.5 * ((stamp - t[a:b]) / 0.056) ** 2)
        lowering[k] = np.max(need[a:b] * weights)
    root[:, 1] -= lowering
    return root


def knee_axis(clip, side, axis):
    # Transfer the source bending plane, not the rig's arbitrary local Z axis.
    p = clip.points
    a, b, c = [p[side + k] for k in ("Hip", "Knee", "Ankle")]
    line = unit(c - a, -Y)
    pole = b - a - dot(b - a, line)[:, None] * line
    default = clip.rotations["Hips"][:, :, 2]

    def project(x):
        return x - axis * dot(axis, x)[:, None]

    forward = unit(project(default), Z)
    weight = smooth((length(pole) / clip.leg(side) - 0.012) / 0.06)
    desired = unit(project(pole), forward)
    out = unit(forward * (1 - weight[:, None]) + desired * weight[:, None], forward)
    for k in range(1, len(out)):
        if weight[k] > 0.96:
            continue
        prev = out[k - 1] - axis[k] * np.dot(out[k - 1], axis[k])
        carry = 0.68 * (1.0 - weight[k])
        out[k] = unit((1.0 - carry) * out[k] + carry * prev, forward[k])
    return out


def solve(clip, rig, *, stride=1.0, use_ik=True):
    if not clip.looping:
        return _solve(clip, rig, stride, use_ik)
    n = len(clip.time) - 1
    window = slice(n, 2 * n + 1)
    baseline, solved = _solve(clip.periodic(), rig, stride, use_ik, window)

    def centre(pose):
        root = pose.root[window].copy()
        deltas = {k: v[window].copy() for k, v in pose.deltas.items()}
        tracks = {
            s: (x[window].copy(), r[window].copy()) for s, (x, r) in pose.tracks.items()
        }
        # Eliminate numerical differences in the transported knee pole across
        # the seam. Leave the accumulated horizontal displacement intact.
        root[-1, 1] = root[0, 1]
        for r in deltas.values():
            r[-1] = r[0]
        for x, r in tracks.values():
            x[-1] = x[0] + root[-1] - root[0]
            r[-1] = r[0]
        return Pose(root, deltas, tracks, pose.diagnostics)

    return centre(baseline), centre(solved)


def _solve(clip, rig, stride, use_ik, window=slice(None)):
    if not np.isfinite(stride) or not 0.05 <= stride <= 3.0:
        raise ValueError("Stride multiplier must be between 0.05 and 3")
    base = fk(clip, rig, stride)
    if not use_ik:
        return base, base
    tracks = targets(clip, rig, base)
    root = pelvis(clip, rig, base, tracks)
    d = base.deltas.copy()
    diagnostics = {
        **base.diagnostics,
        "max_pelvis_lowering_m": float(np.max((base.root[:, 1] - root[:, 1])[window])),
        "max_reach_error_m": {},
        "unreachable_support_frames": {},
    }
    for index, s in enumerate(SIDES):
        thigh, shin, foot = [s + key for key in ("Hip", "Knee", "Ankle")]
        hip = root + mv(d["Hips"], rig.rest[thigh])
        a, b = rig.legs[s]
        goal, rotation = tracks[s]
        v = goal - hip
        axis = unit(v, -Y)
        distance = np.clip(length(v), abs(a - b) + 1e-6 * (a + b), 0.99995 * (a + b))
        end = hip + axis * distance[:, None]
        err = length(goal - end)
        active = clip.contacts[:, index * 2 : index * 2 + 2].any(1)
        diagnostics["max_reach_error_m"][s] = float(err[window].max())
        diagnostics["unreachable_support_frames"][s] = int(
            np.sum((active & (err > 1e-5))[window])
        )
        along = (a * a + distance**2 - b * b) / (2 * distance)
        bend = np.sqrt(np.maximum(0.0, a * a - along**2))
        knee = hip + along[:, None] * axis + bend[:, None] * knee_axis(clip, s, axis)
        # Minimal swing updates preserve the transported source twist.
        for role, offset, target in zip(
            (thigh, shin), reaches(rig, s), (knee - hip, end - knee)
        ):
            d[role] = align(mv(d[role], offset), target) @ d[role]
        d[foot] = rotation @ rig.shoes[s].frame.T
        tracks[s] = (end, rotation)
    return base, Pose(root, d, tracks, diagnostics)


def channels(rig, pose, *, in_place=False, root_node=None, cycle_time=None):
    """Convert world-space motion deltas to the existing target's local axes."""
    graph = rig.graph
    basis = rig.basis
    values = {}
    moved = {rig.idx[k]: basis @ rot @ basis.T for k, rot in pose.deltas.items()}
    inherited = {-1: I}
    for j in graph.order:
        if j not in rig.relevant:
            continue
        parent = graph.parent[j]
        prior = inherited[parent]
        inherited[j] = moved.get(j, prior)
        if j in moved:
            pr = rig.world_rot[parent] if parent >= 0 else I
            local = pr.T @ transpose(prior) @ moved[j] @ rig.world_rot[j]
            values[j, "rotation"] = quats(local)
    i = rig.idx["Hips"]
    travel = pose.root.copy()
    travel[:, 1] = 0
    if cycle_time is not None:
        # Keep the periodic pelvis sway on Hips. Only the linear stride belongs
        # to the game controller or separate root bone.
        travel = cycle_time[:, None] / cycle_time[-1] * (travel[-1] - travel[0])
    world_travel = np.einsum("ni,ji->nj", travel, basis)

    def local_vector(node, v):
        parent = graph.parent[node]
        return (
            np.einsum("ni,ji->nj", v, np.linalg.inv(graph.world[parent, :3, :3]))
            if parent >= 0
            else v
        )

    if root_node is not None:
        if in_place:
            raise ValueError("Choose either root separation or in-place output")
        roots = [
            j
            for j in graph.ancestors(i)
            if graph.name(j) == root_node or j == root_node
        ]
        if len(roots) != 1:
            raise ValueError("Root node must name one existing ancestor of Hips")
        j = roots[0]
        values[j, "translation"] = graph.local[j, :3, 3] + local_vector(j, world_travel)
    root = pose.root - travel if in_place or root_node is not None else pose.root
    world = np.einsum("ni,ji->nj", root, basis) + rig.origin
    parent = graph.parent[i]
    values[i, "translation"] = local_vector(
        i, world - (graph.world[parent, :3, 3] if parent >= 0 else 0.0)
    )
    return values, world_travel
