"""Bound stance error introduced by an engine's glTF LINEAR key interpolation."""

from __future__ import annotations
from dataclasses import replace
import numpy as np

from .math3 import Y, align, dot, length, mv, qmatrix, quats, slerp, transpose, unit
from .motion import PARENTS, SIDES
from .solve import Pose, reaches


def middle(r):
    q = quats(r)
    return qmatrix(slerp(q[:-1], q[1:], 0.5))


def local_midpoints(deltas):
    # Quaternion interpolation commutes with fixed basis changes. Predict the
    # engine pose from LOCAL rotations, including static intervening bones.
    mids = {}
    for k, parent in PARENTS.items():
        if k not in deltas:
            continue
        while parent is not None and parent not in deltas:
            parent = PARENTS[parent]
        mids[k] = (
            middle(deltas[k])
            if parent is None
            else mids[parent] @ middle(transpose(deltas[parent]) @ deltas[k])
        )
    return mids


def avg(a):
    return 0.5 * (a[:-1] + a[1:])


def insert(a, extra, which):
    n = len(a)
    dst = np.empty((n + int(which.sum()), *a.shape[1:]), a.dtype)
    ix = np.arange(n) + np.r_[0, np.cumsum(which)]
    dst[ix] = a
    dst[ix[:-1][which] + 1] = extra[which]
    return dst


def refine(clip, rig, pose, tolerance_mm=0.15):
    if not 0 <= tolerance_mm <= 10:
        raise ValueError("Interpolation tolerance must be in [0, 10] mm")
    if tolerance_mm == 0:
        return clip, pose
    t, contacts = clip.time, clip.contacts
    tol = tolerance_mm * 0.001
    added = []
    for _ in range(7):
        d = local_midpoints(pose.deltas)
        root = avg(pose.root)
        active = contacts[:-1] & contacts[1:]
        add = np.zeros(len(root), bool)
        inputs = {}
        lowering = np.zeros(len(root))
        for i, s in enumerate(SIDES):
            mask = active[:, 2 * i : 2 * i + 2]
            stance = mask.any(1)
            a, b = reaches(rig, s)
            shoe = rig.shoes[s]
            hip = mv(d["Hips"], rig.rest[s + "Hip"])
            knee = mv(d[s + "Hip"], a)
            ankle = root + hip + knee + mv(d[s + "Knee"], b)
            rot = d[s + "Ankle"] @ shoe.frame
            prev, prev_rot = pose.tracks[s]
            target_rot = middle(prev_rot)
            marker = shoe.markers[mask[:, 1].astype(int)]
            target = (
                avg(prev) + mv(avg(prev_rot) - target_rot, marker) * stance[:, None]
            )
            true_height = ankle[:, 1] - shoe.clearance(rot)
            h = shoe.clearance(target_rot)
            target[:, 1] = np.where(stance, h, np.maximum(target[:, 1], h))
            delta = ankle - target + mv(rot - target_rot, marker)
            add |= (true_height < -tol) | (
                stance & ((length(delta[:, [0, 2]]) > tol) | (abs(true_height) > tol))
            )
            total = rig.legs[s].sum() * 0.99995
            v = target - root - hip
            correction = (
                -np.sqrt(np.maximum(total**2 - v[:, 0] ** 2 - v[:, 2] ** 2, 0.0))
                - v[:, 1]
            )
            lowering = np.maximum(lowering, np.minimum(correction, 0.035 * rig.span))
            inputs[s] = (hip, knee, target, target_rot)
        add &= np.diff(t) > 1 / 1920.0
        if not add.any():
            break
        if len(t) + add.sum() > 100000:
            raise ValueError(
                "Too many interpolated keys. Increase --tolerance-mm or split the clip"
            )
        root[:, 1] -= lowering
        tracks = {}
        for s in SIDES:
            a, b = rig.legs[s]
            offset, knee_hint, target, rot = inputs[s]
            hip = root + offset
            direction = unit(target - hip, -Y)
            dist = np.clip(
                length(target - hip), abs(a - b) + 1e-6 * (a + b), 0.99995 * (a + b)
            )
            ankle = hip + dist[:, None] * direction
            pole = unit(
                knee_hint - direction * dot(knee_hint, direction)[:, None],
                d["Hips"][:, :, 2],
            )
            h = (a * a - b * b + dist**2) / (2 * dist)
            knee = (
                hip
                + h[:, None] * direction
                + np.sqrt(np.maximum(0.0, a * a - h * h))[:, None] * pole
            )
            for role, rest, v in zip(
                (s + "Hip", s + "Knee"), reaches(rig, s), (knee - hip, ankle - knee)
            ):
                d[role] = align(mv(d[role], rest), v) @ d[role]
            d[s + "Ankle"] = rot @ rig.shoes[s].frame.T
            old, old_rot = pose.tracks[s]
            tracks[s] = (insert(old, ankle, add), insert(old_rot, rot, add))
        added.append(int(add.sum()))
        pose = Pose(
            insert(pose.root, root, add),
            {k: insert(a, d[k], add) for k, a in pose.deltas.items()},
            tracks,
            dict(pose.diagnostics),
        )
        t = insert(t, avg(t), add)
        contacts = insert(contacts, active, add)
    pose.diagnostics.update(
        interpolation_tolerance_mm=tolerance_mm, inserted_per_pass=added
    )
    # Only time and support are consumed by the downstream baker.
    return replace(clip, time=t, contacts=contacts), pose
