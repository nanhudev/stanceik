"""Sparse leg rotation keys for glTF's local quaternion interpolation.

Leave every measured timestamp and translation untouched. Mid-stance,
measure the FK drift of the heel or toe and correct only offending arcs.
The same keys apply to world motion and to its root/in-place decomposition.
"""

from __future__ import annotations
import numpy as np
from stance_retarget.math3 import align, length, mv, transpose, unit, quats
from stance_retarget.subframes import avg, middle, insert
from .rig import orthogonal, UP


def _side(rig, side, contacts, tol):
    def bone(name):
        return rig.bones[rig.indices[side + name]]

    t = rig.time
    root = rig.bones[0].position
    pelvis = rig.bones[0].world
    hip, knee, ankle = (bone(k) for k in ("Hip", "Knee", "Ankle"))
    a, b = map(np.linalg.norm, (knee.offset, ankle.offset))
    rest = np.stack([bone("Heel").offset, bone("Toe").offset])
    thigh, shin, shoe = hip.world, knee.world, ankle.world
    total = len(t)
    for _ in range(4):
        active = contacts[:-1] & contacts[1:]
        planted = active.any(1)
        if not planted.any():
            break
        # Predict the animation player's pose by interpolating LOCAL frames.
        P = middle(pelvis)
        U = P @ middle(transpose(pelvis) @ thigh)
        V = U @ middle(transpose(thigh) @ shin)
        W = V @ middle(transpose(shin) @ shoe)
        H = avg(root) + mv(P, hip.offset)
        K = H + mv(U, knee.offset)
        A = K + mv(V, ankle.offset)
        tip = (
            root
            + mv(pelvis, hip.offset)
            + mv(thigh, knee.offset)
            + mv(shin, ankle.offset)
        )
        marker = rest[active[:, 1].astype(int)]
        projected = A + mv(W, marker)
        goal = avg(tip) + mv(avg(shoe), marker)
        error = length(projected - goal)
        use = planted & (error > tol) & (np.diff(t) > 1.0 / 960.0)
        if not use.any():
            break
        rot = middle(shoe)
        target = goal - mv(rot, marker)
        sole = np.minimum(mv(rot, rest[0])[:, 1], mv(rot, rest[1])[:, 1])
        target[:, 1] = np.maximum(target[:, 1], -sole)
        line = target - H
        r = np.clip(length(line), abs(a - b) + 1e-6, a + b - 1e-6)
        axis = unit(line, -UP)
        d = (r * r + a * a - b * b) / (2 * r)
        perp = orthogonal(axis, K - H)
        bend = (
            H
            + axis * d[:, None]
            + perp * np.sqrt(np.maximum(0.0, a * a - d * d))[:, None]
        )
        foot = H + r[:, None] * axis
        u = align(K - H, bend - H) @ U
        v = align(A - K, foot - bend) @ V
        use &= length(foot + mv(rot, marker) - goal) < error - 0.1 * tol
        use &= length(bend - K) < 0.10 * (a + b)
        if not use.any():
            break
        if len(t) + int(use.sum()) > min(32000, 9 * total):
            break
        pelvis, thigh, shin, shoe, root, t, contacts = (
            insert(x, y, use)
            for x, y in zip(
                (pelvis, thigh, shin, shoe, root, t, contacts),
                (P, u, v, rot, avg(root), avg(t), active),
            )
        )
    if len(t) == total:
        return {}
    return {
        node.name: (t, quats(transpose(parent) @ child))
        for node, parent, child in [
            (hip, pelvis, thigh),
            (knee, thigh, shin),
            (ankle, shin, shoe),
        ]
    }


def rotations(rig, mask=None, tolerance_mm=0.2):
    if not (0 < tolerance_mm <= 10):
        raise ValueError("interpolation_tolerance")
    if mask is None:
        # For a newly spliced cycle, only constrain markers still near the floor.
        names = ["LeftHeel", "LeftToe", "RightHeel", "RightToe"]
        floor = np.stack(
            [rig.bones[rig.indices[k]].position[:, 1] for k in names], axis=1
        )
        mask = np.repeat(rig.contacts, 2, axis=1) & (np.abs(floor) < 0.005)
    if mask.shape != (len(rig.time), 4):
        raise ValueError("marker_flags")
    out = {}
    for i, side in enumerate(("Left", "Right")):
        out.update(_side(rig, side, mask[:, i * 2 : i * 2 + 2], tolerance_mm * 0.001))
    return out
