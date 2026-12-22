"""Reconstruct a fixed-length, Y-up skeleton from solved joint locations.

The solver deals in landmarks. The exported rig has one translation channel
(the hips), a rest T pose in metres and one local quaternion per bone.
"""

from dataclasses import dataclass
import numpy as np
from scipy.spatial.transform import Rotation

UP = np.array([0.0, 1.0, 0.0])
SIDE = np.array([1.0, 0.0, 0.0])
FWD = np.array([0.0, 0.0, 1.0])


def unit(x, default=UP):
    norm = np.linalg.norm(x, axis=-1, keepdims=True)
    return np.where(norm > 1e-7, x / np.maximum(norm, 1e-7), default)


def dot(a, b):
    return (a * b).sum(axis=-1, keepdims=True)


def orthogonal(axis, hint):
    fallback = np.eye(3)[np.argmin(np.abs(axis), axis=1)]
    lateral = fallback - dot(fallback, axis) * axis
    return unit(hint - dot(hint, axis) * axis, unit(lateral))


def oriented(primary, secondary, i, j):
    x = unit(primary)
    y = orthogonal(x, secondary)
    slots = [None] * 3
    slots[i] = x
    slots[j] = y
    slots[3 - i - j] = np.cross(x, y) * (1 if (j - i) % 3 == 1 else -1)
    return np.stack(slots, axis=2)


def transported(primary, hint, i, j):
    """Transport roll near pole singularities instead of independently flipping it."""
    axis = unit(primary)
    dirs = orthogonal(axis, hint)
    guide = np.broadcast_to(hint, axis.shape)
    weight = np.linalg.norm(guide - axis * dot(guide, axis), axis=1)
    out = dirs.copy()
    for k in range(1, len(out)):
        previous = out[k - 1] - np.dot(out[k - 1], axis[k]) * axis[k]
        if np.linalg.norm(previous) < 1e-6:
            continue
        previous /= np.linalg.norm(previous)
        desired = dirs[k]
        if np.dot(desired, previous) < 0:
            desired = -desired
        share = np.clip((weight[k] - 0.04) * 0.62, 0, 0.48)
        out[k] = unit(previous * (1 - share) + desired * share)
    return oriented(axis, out, i, j)


def continuous(rot):
    q = Rotation.from_matrix(rot).as_quat()
    if len(q) > 1:
        flip = np.where(np.sum(q[:-1] * q[1:], axis=1) < 0.0, -1.0, 1.0)
        q[1:] *= np.cumprod(flip)[:, None]
    return q


@dataclass
class Bone:
    name: str
    parent: int
    offset: np.ndarray
    rest: np.ndarray
    world: np.ndarray
    local: np.ndarray
    position: np.ndarray


@dataclass
class Rig:
    time: np.ndarray
    bones: list[Bone]
    fps: float
    contacts: np.ndarray

    @property
    def indices(self):
        return {b.name: i for i, b in enumerate(self.bones)}


def make_rig(motion):
    p = motion["joints"]
    t = np.asarray(motion["t"], float)
    if len(t) < 2 or np.any(~np.isfinite(t)) or np.any(np.diff(t) <= 0):
        raise ValueError("time_samples")
    for values in p.values():
        if not np.isfinite(values).all() or values.shape != (len(t), 3):
            raise ValueError("landmarks")
    bones = []
    known = {}

    def size(a, b):
        return float(np.median(np.linalg.norm(p[b] - p[a], axis=1)))

    def add(name, parent, offset, world):
        offset = np.asarray(offset, float)
        if parent is None:
            rest = offset.copy()
            position = p["Hips"]
            local = world
            index = -1
        else:
            index = known[parent]
            par = bones[index]
            rest = par.rest + offset
            position = par.position + par.world @ offset
            local = np.swapaxes(par.world, 1, 2) @ world
        known[name] = len(bones)
        bones.append(
            Bone(name, index, offset, rest, world, continuous(local), position)
        )
        return bones[-1]

    torso = unit(p["Chest"] - p["Hips"])
    pelvis = oriented(p["LeftHip"] - p["RightHip"], torso, 0, 1)
    chest = oriented(p["LeftShoulder"] - p["RightShoulder"], torso, 0, 1)
    shoulder_x = chest[:, :, 0]
    lateral = pelvis[:, :, 0]
    head = oriented(p["Head"] - p["Neck"], shoulder_x, 1, 0)
    add("Hips", None, np.zeros(3), pelvis)
    predicted = p["Hips"] + pelvis[:, :, 1] * size("Hips", "Spine")
    back = oriented(p["Chest"] - predicted, lateral + shoulder_x, 1, 0)
    add("Spine", "Hips", UP * size("Hips", "Spine"), back)
    add("Chest", "Spine", UP * size("Spine", "Chest"), chest)
    add("Neck", "Chest", UP * size("Chest", "Neck"), head)
    add("Head", "Neck", UP * size("Neck", "Head"), head)

    for name, sign in [("Left", 1.0), ("Right", -1.0)]:
        shoulder, elbow, wrist = [name + k for k in ["Shoulder", "Elbow", "Wrist"]]
        axis = SIDE * sign
        upper = transported(sign * (p[elbow] - p[shoulder]), chest[:, :, 2], 0, 2)
        lower = transported(sign * (p[wrist] - p[elbow]), upper[:, :, 2], 0, 2)
        add(shoulder, "Chest", axis * size("Chest", shoulder), upper)
        add(elbow, shoulder, axis * size(shoulder, elbow), lower)
        add(wrist, elbow, axis * size(elbow, wrist), lower)

    for name, sign in [("Left", 1.0), ("Right", -1.0)]:
        hip, knee, ankle, heel, toe = [
            name + k for k in ["Hip", "Knee", "Ankle", "Heel", "Toe"]
        ]
        thigh = transported(p[hip] - p[knee], lateral, 1, 0)
        shin = transported(p[knee] - p[ankle], thigh[:, :, 0], 1, 0)
        shoe = oriented(p[toe] - p[heel], p[ankle] - p[heel], 2, 1)
        add(hip, "Hips", SIDE * sign * size("Hips", hip), thigh)
        add(knee, hip, -UP * size(hip, knee), shin)
        add(ankle, knee, -UP * size(knee, ankle), shoe)
        for child in (toe, heel):
            offset = np.median(
                np.einsum("tji,tj->ti", shoe, p[child] - p[ankle]), axis=0
            )
            add(child, ankle, offset, shoe)
    return Rig(t - t[0], bones, motion["fps"], motion["contacts"])


def check_roundtrip(rig, motion):
    error = {}
    for bone in rig.bones:
        err = np.linalg.norm(bone.position - motion["joints"][bone.name], axis=1)
        error[bone.name] = float(err.max())
    return error
