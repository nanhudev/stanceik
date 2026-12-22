"""Animated glTF 2.0 and fixed-rate Biovision Hierarchy output."""

import json
from pathlib import Path
import struct
import warnings

import numpy as np
from scipy.interpolate import interp1d
from scipy.spatial.transform import Rotation, Slerp

from .avatar import avatar


def align(data, byte=b"\0"):
    return data + byte * ((-len(data)) % 4)


def glb(
    rig,
    palette="ocean",
    *,
    root_motion=None,
    clip="Motion",
    metadata=None,
    leg_keys=None,
):
    v, f, n, colour, joint = avatar(rig, palette)
    buffer = bytearray()
    views, accessors = [], []

    def add(arr, shape, *, dtype="<f4", target=None, bounds=False):
        vals = np.ascontiguousarray(arr, dtype=dtype)
        if not np.isfinite(vals).all():
            raise ValueError("nonfinite_geometry")
        raw = vals.tobytes()
        view = {"buffer": 0, "byteLength": len(raw), "byteOffset": len(buffer)}
        if target:
            view["target"] = target
        item = {
            "bufferView": len(views),
            "type": shape,
            "count": len(vals),
            "componentType": {"<f4": 5126, "<u2": 5123, "<u4": 5125}[dtype],
        }
        if bounds:
            rows = vals.reshape(len(vals), -1)
            item.update(min=rows.min(0).tolist(), max=rows.max(0).tolist())
        views.append(view)
        accessors.append(item)
        buffer.extend(align(raw))
        return len(accessors) - 1

    nodes = []
    inverses = []
    split = int(root_motion is not None)
    if split:
        nodes.append({"name": "Root", "children": [1]})
        inverses.append(np.eye(4))
    for b in rig.bones:
        entry = {"name": b.name, "translation": b.offset.tolist()}
        if b.parent >= 0:
            nodes[b.parent + split].setdefault("children", []).append(len(nodes))
        nodes.append(entry)
        inv = np.eye(4)
        inv[:3, 3] = -b.rest
        inverses.append(inv.T)
    parents = list(range(len(nodes)))
    mesh_index = len(nodes)
    nodes.append({"name": "StanceIK", "mesh": 0, "skin": 0})
    joints = np.zeros((len(v), 4), dtype="<u2")
    joints[:, 0] = joint + split
    weights = np.zeros((len(v), 4), dtype="<f4")
    weights[:, 0] = 1.0
    attrib = {
        "POSITION": add(v, "VEC3", bounds=True, target=34962),
        "NORMAL": add(n, "VEC3", target=34962),
        "COLOR_0": add(colour, "VEC3", target=34962),
        "JOINTS_0": add(joints, "VEC4", dtype="<u2", target=34962),
        "WEIGHTS_0": add(weights, "VEC4", target=34962),
    }
    prim = {
        "attributes": attrib,
        "indices": add(f.ravel(), "SCALAR", dtype="<u4", target=34963),
        "material": 0,
        "mode": 4,
    }
    skin = {
        "name": "StanceIK",
        "joints": parents,
        "skeleton": 0,
        "inverseBindMatrices": add(inverses, "MAT4"),
    }
    time = add(rig.time, "SCALAR", bounds=True)
    if np.any(np.diff(rig.time.astype(np.float32)) <= 0):
        raise ValueError("timestamp_precision")
    keys, channels = [], []

    def animate(j, channel, values, shape, dates=time):
        channels.append({"sampler": len(keys), "target": {"node": j, "path": channel}})
        keys.append(
            {"input": dates, "output": add(values, shape), "interpolation": "LINEAR"}
        )

    if split:
        animate(0, "translation", root_motion, "VEC3")
    animate(split, "translation", rig.bones[0].position, "VEC3")
    samplers = {}
    for j, b in enumerate(rig.bones):
        if leg_keys and b.name in leg_keys:
            t, q = leg_keys[b.name]
            if id(t) not in samplers:
                if not np.all(np.diff(t.astype("f")) > 0):
                    raise ValueError("timestamp_precision")
                samplers[id(t)] = add(t, "SCALAR", bounds=True)
            animate(j + split, "rotation", q, "VEC4", samplers[id(t)])
        else:
            animate(j + split, "rotation", b.local, "VEC4")
    doc = {
        "asset": {"generator": "StanceIK", "version": "2.0"},
        "scene": 0,
        "scenes": [{"nodes": [0, mesh_index]}],
        "nodes": nodes,
        "skins": [skin],
        "meshes": [{"name": "Runner", "primitives": [prim]}],
        "materials": [
            {
                "name": "Fabric",
                "pbrMetallicRoughness": {
                    "roughnessFactor": 0.76,
                    "metallicFactor": 0.0,
                },
            }
        ],
        "animations": [{"name": clip, "channels": channels, "samplers": keys}],
        "buffers": [{"byteLength": len(buffer)}],
        "bufferViews": views,
        "accessors": accessors,
        "extras": {"fps": float(rig.fps), "frameCount": len(rig.time)},
    }
    if metadata is not None:
        doc["animations"][0]["extras"] = metadata
    head = align(json.dumps(doc, allow_nan=False, separators=(",", ":")).encode(), b" ")
    return (
        struct.pack("<4sII", b"glTF", 2, 28 + len(head) + len(buffer))
        + struct.pack("<I4s", len(head), b"JSON")
        + head
        + struct.pack("<I4s", len(buffer), b"BIN\0")
        + buffer
    )


def bvh(rig, rate=None):
    """BVH in metres. Only Hips translates. Resample irregular clips with SLERP."""
    fps = rig.fps if rate is None else float(rate)
    if not 0.0 < fps <= 240:
        raise ValueError("fps")
    frames = max(2, int(round(rig.time[-1] * fps)) + 1)
    if frames > 200_000:
        raise ValueError("duration")
    times = np.linspace(0.0, rig.time[-1], frames)
    top = ["HIERARCHY"]
    columns = []

    def offset(v):
        return "OFFSET " + " ".join(f"{x:.8f}" for x in v)

    def write(index, depth):
        joint = rig.bones[index]
        prefix = "  " * depth
        root = index == 0
        top.extend(
            [
                prefix + ("ROOT " if root else "JOINT ") + joint.name,
                prefix + "{",
                prefix + "  " + offset(joint.offset),
            ]
        )
        spec = "6 Xposition Yposition Zposition " if root else "3 "
        top.append(prefix + "  CHANNELS " + spec + "Zrotation Xrotation Yrotation")
        if root:
            columns.append(interp1d(rig.time, joint.position, axis=0)(times))
        rotations = Slerp(rig.time, Rotation.from_quat(joint.local))(times)
        with warnings.catch_warnings():
            warnings.filterwarnings(
                "ignore", message="Gimbal lock detected.*", category=UserWarning
            )
            ang = rotations.as_euler("ZXY")
        columns.append(np.rad2deg(np.unwrap(ang, axis=0)))
        children = [i for i, b in enumerate(rig.bones) if b.parent == index]
        for j in children:
            write(j, depth + 1)
        if not children:
            tip = joint.offset / max(1e-6, np.linalg.norm(joint.offset))
            length = (
                0.115
                if joint.name == "Head"
                else 0.095
                if joint.name.endswith("Wrist")
                else 0.028
            )
            top.extend(
                [
                    prefix + "  End Site",
                    prefix + "  {",
                    prefix + "    " + offset(length * tip),
                    prefix + "  }",
                ]
            )
        top.append(prefix + "}")

    write(0, 0)
    top.extend(["MOTION", f"Frames: {frames}", f"Frame Time: {times[1]:.10f}"])
    rows = np.hstack(columns)
    top.extend(" ".join(f"{x:.7f}" for x in row) for row in rows)
    return "\n".join(top) + "\n"


def save(rig, directory, stem="motion", palette="ocean", *, leg_keys=None):
    path = Path(directory)
    path.mkdir(parents=True, exist_ok=True)
    (path / (stem + ".glb")).write_bytes(glb(rig, palette, leg_keys=leg_keys))
    (path / (stem + ".bvh")).write_text(bvh(rig), encoding="ascii")
