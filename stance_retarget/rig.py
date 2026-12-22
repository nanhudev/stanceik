"""Resolve the deform hierarchy and measure the target in anatomical coordinates."""

from __future__ import annotations
from dataclasses import dataclass
import json
from pathlib import Path
import re
import numpy as np

from .gltf import Graph, rigid
from .math3 import Y, Z, length, unit
from .motion import PARENTS, SIDES

HUMAN = {
    "hips": "Hips",
    "spine": "Spine",
    "chest": "Chest",
    "upperChest": "Chest",
    "neck": "Neck",
    "head": "Head",
}
for side in SIDES:
    for role, source in [
        ("UpperArm", "Shoulder"),
        ("LowerArm", "Elbow"),
        ("Hand", "Wrist"),
        ("UpperLeg", "Hip"),
        ("LowerLeg", "Knee"),
        ("Foot", "Ankle"),
        ("Toes", "Toe"),
    ]:
        HUMAN[side.lower() + role] = side + source

TORSO = {
    "Hips": ["hips", "pelvis", "hip", "cog"],
    "Spine": ["spine", "spine0", "spine1", "lowerback", "abdomen", "waist"],
    "Chest": [
        "upperchest",
        "spine3",
        "spine2",
        "chest",
        "spine1",
        "upperbody",
        "thorax",
    ],
    "Neck": ["neck", "neck1", "neck0"],
    "Head": ["head", "head1"],
}
LIMBS = {
    "Shoulder": ["upperarm", "arm", "uparm", "humerus", "shoulder"],
    "Elbow": ["lowerarm", "forearm", "elbow"],
    "Wrist": ["hand", "wrist"],
    "Hip": ["upperleg", "upleg", "thigh", "hip"],
    "Knee": ["lowerleg", "leg", "shin", "calf", "knee"],
    "Ankle": ["foot", "ankle"],
    "Toe": ["toebase", "toes", "toe", "ball"],
    "Heel": ["heel"],
}


def token(name):
    # Preserve L/R suffixes but discard common namespaces, deform prefixes and case.
    text = re.sub("[^a-z0-9]", "", re.split(r"[:|/]", name.lower())[-1])
    text = re.sub(
        r"^(?:mixamorig\d*|jbip[c]?|bip0*1|def|armature|skeleton|bone)+", "", text
    )
    text = re.sub(r"0+([0-9]+)$", r"\1", text)
    return text


def aliases(role):
    if role in TORSO:
        return TORSO[role]
    side = next(s for s in SIDES if role.startswith(s))
    names = LIMBS[role[len(side) :]]
    return [
        s + n if pre else n + s
        for n in names
        for pre in (True, False)
        for s in (side.lower(), side[0].lower())
    ]


def role_map(doc):
    ext = doc.get("extensions", {})
    raw = ext.get("VRMC_vrm", {}).get("humanoid", {}).get("humanBones", {})
    vrm0 = ext.get("VRM", {}).get("humanoid", {}).get("humanBones", [])
    human = {r["bone"]: r["node"] for r in vrm0 if "bone" in r and "node" in r}
    human.update({name: r["node"] for name, r in raw.items() if "node" in r})
    return {role: human[k] for k, role in HUMAN.items() if k in human}


def candidates(asset, graph, skin=None):
    skins = asset.doc.get("skins", [])
    used = {n["skin"] for n in graph.nodes if "mesh" in n and "skin" in n}
    if not used or any(not 0 <= j < len(skins) for j in used):
        raise ValueError("Expected at least one mesh bound to a glTF skin")
    if skin is not None:
        if skin not in used:
            raise ValueError("No skinned mesh uses the requested skin index")
        used = {skin}
    ids = set()
    for j in used:
        for i in skins[j]["joints"]:
            if not 0 <= i < len(graph.nodes):
                raise ValueError("Invalid skin joint index")
            ids.add(i)
            ids.update(graph.ancestors(i))
    return sorted(ids)


def resolve(asset, graph, explicit=None, skin=None):
    pool = candidates(asset, graph, skin)
    table = {i: token(graph.name(i)) for i in pool}
    explicit = explicit or {}
    if not isinstance(explicit, dict):
        raise ValueError(
            "Use a JSON object mapping source joints to target names or node indices"
        )
    found, how = {}, {}
    for key, value in explicit.items():
        role = HUMAN.get(key, key)
        if role not in PARENTS:
            raise ValueError("Unknown source role: " + key)
        ids = (
            [value]
            if type(value) is int and value in pool
            else [j for j in pool if graph.name(j) == value]
        )
        if len(ids) != 1:
            raise ValueError(
                f"{role}: target {value!r} is missing or ambiguous. Supply its node index"
            )
        found[role] = ids[0]
        how[role] = "explicit"
    for role, idx in role_map(asset.doc).items():
        if role not in found and idx in pool and idx not in found.values():
            found[role] = idx
            how[role] = "humanoid"
    for role in PARENTS:
        if role in found:
            continue
        for name in aliases(role):
            ids = [j for j, x in table.items() if x == name and j not in found.values()]
            if len(ids) > 1:
                raise ValueError(
                    f"{role}: ambiguous targets {ids}. Set an explicit mapping"
                )
            if ids:
                found[role] = ids[0]
                how[role] = "name"
                break
    required = ["Hips", "Head"] + [
        s + j
        for s in SIDES
        for j in ("Shoulder", "Elbow", "Wrist", "Hip", "Knee", "Ankle")
    ]
    missing = [k for k in required if k not in found]
    if missing:
        raise ValueError(
            "Missing targets: " + ", ".join(missing) + ". Use --inspect and --map"
        )
    if len(set(found.values())) != len(found):
        raise ValueError("Each mapped joint must be distinct")
    for role, i in found.items():
        expected = PARENTS[role]
        while expected and expected not in found:
            expected = PARENTS[expected]
        if expected and found[expected] not in graph.ancestors(i):
            raise ValueError(
                f"{role} ({graph.name(i)}) is not below {expected}. Check mapping"
            )
    return found, how


def bind_products(asset, skin, graph):
    joints = np.asarray(skin["joints"], int)
    bind = np.tile(np.eye(4), (len(joints), 1, 1))
    if "inverseBindMatrices" in skin:
        bind = (
            asset.array(skin["inverseBindMatrices"])
            .astype(float)
            .reshape(-1, 4, 4)
            .transpose(0, 2, 1)
        )
        if len(bind) != len(joints):
            raise ValueError("Inverse bind matrix count does not match skin")
    return joints, graph.world[joints] @ bind


def samples(asset, graph, idx, skin_index=None):
    """Find shoe support in evaluated bind coordinates, including toe descendants."""
    parts = {s: [] for s in SIDES}
    total = 0
    max_disagreement = 0.0
    for node in graph.nodes:
        if (
            "mesh" not in node
            or "skin" not in node
            or (skin_index is not None and node["skin"] != skin_index)
        ):
            continue
        skin = asset.doc["skins"][node["skin"]]
        joints, world = bind_products(asset, skin, graph)
        # The per-joint world times inverse bind products agree in a true rest pose.
        if "inverseBindMatrices" in skin:
            max_disagreement = max(
                max_disagreement, float(np.max(np.abs(world - world[:1])))
            )
        feet = {
            s: np.asarray(
                [
                    k == idx[s + "Ankle"] or idx[s + "Ankle"] in graph.ancestors(k)
                    for k in joints
                ]
            )
            for s in SIDES
        }
        for prim in asset.doc["meshes"][node["mesh"]]["primitives"]:
            attrs = prim["attributes"]
            if "JOINTS_0" not in attrs or "WEIGHTS_0" not in attrs:
                raise ValueError("Skinned primitive is missing JOINTS_0 or WEIGHTS_0")
            xyz = asset.array(attrs["POSITION"]).astype(float)
            total += len(xyz)
            ids = []
            weights = []
            for k in range(8):
                if f"JOINTS_{k}" not in attrs:
                    break
                ids.append(asset.array(attrs[f"JOINTS_{k}"]).astype(int))
                weights.append(asset.array(attrs[f"WEIGHTS_{k}"]).astype(float))
            ids = np.hstack(ids)
            w = np.hstack(weights)
            if (
                ids.shape != w.shape
                or len(ids) != len(xyz)
                or ids.min() < 0
                or ids.max() >= len(joints)
            ):
                raise ValueError("Invalid skin indices")
            if (w < 0).any() or (w.sum(1) < 1e-7).any():
                raise ValueError("Unweighted or negative-weight target vertices")
            w /= w.sum(1, keepdims=True)
            for s in SIDES:
                use = (feet[s][ids] * w).sum(1) >= 0.60
                if not use.any():
                    continue
                dest = np.zeros((int(use.sum()), 3))
                for col in range(ids.shape[1]):
                    mat = world[ids[use, col]]
                    dest += w[use, col : col + 1] * (
                        np.einsum("nij,nj->ni", mat[:, :3, :3], xyz[use])
                        + mat[:, :3, 3]
                    )
                parts[s].append(dest)
    if not total:
        raise ValueError("Empty character skin")
    return (
        {s: np.vstack(v) if v else None for s, v in parts.items()},
        total,
        max_disagreement,
    )


@dataclass
class Shoe:
    frame: np.ndarray
    points: np.ndarray
    markers: np.ndarray
    method: str

    def clearance(self, rotations):
        # Lowest transformed weighted shoe point. Bound working memory per batch.
        h = np.full(len(rotations), -np.inf)
        for j in range(0, len(self.points), 1024):
            sample = self.points[j : j + 1024]
            for a in range(0, len(rotations), 512):
                stop = a + 512
                h[a:stop] = np.maximum(
                    h[a:stop],
                    -(np.einsum("ti,pi->tp", rotations[a:stop, 1], sample)).min(1),
                )
        return h


def shoe(side, points, rest, leg):
    ankle = rest[side + "Ankle"]
    toe = rest.get(side + "Toe", ankle + np.array([0.0, -0.075, 0.205]) * leg) - ankle
    front = unit(toe * [1.0, 0.0, 1.0], Z)
    frame = np.column_stack([np.cross(Y, front), Y, front])
    if points is not None:
        local = np.einsum("pi,ij->pj", points - ankle, frame)
        local = local[(length(local) < 0.85 * leg) & (local[:, 1] > -0.45 * leg)]
        if len(local) >= 6 and -0.4 * leg < local[:, 1].min() < -0.005 * leg:
            lo = local[:, 1].min()
            # First try the real flat patch. A fixed thick slice also picks up
            # bevels above the ground, producing measurable heel/toe skating.
            for band in (0.00015, 0.001, 0.004, 0.012, 0.025):
                bottom = local[local[:, 1] < lo + band * leg]
                span = np.ptp(bottom[:, 2])
                if span < max(0.08 * leg, 0.52 * np.ptp(local[:, 2])):
                    continue
                ends = [bottom[:, 2].min(), bottom[:, 2].max()]
                markers = []
                for z in ends:
                    edge = bottom[abs(bottom[:, 2] - z) < 0.0002 * leg]
                    x = 0.5 * (edge[:, 0].min() + edge[:, 0].max())
                    markers.append([x, lo, z])
                return Shoe(frame, local, np.array(markers), "weighted_skin")
    # Skeleton-only fallback when the target has no weighted shoe geometry.
    toe = toe @ frame
    low = min(-0.075 * leg, float(toe[1]))
    offsets = np.array(
        [[0, low, -0.06 * leg], [0, low, max(float(toe[2]), 0.16 * leg)]]
    )
    return Shoe(frame, offsets, offsets.copy(), "estimated_sole")


class Character:
    def __init__(self, asset, mapping=None, skin=None, floor=0.0):
        self.asset = asset
        graph = self.graph = Graph.read(asset.doc)
        if isinstance(mapping, (str, Path)):
            mapping = json.loads(Path(mapping).read_text(encoding="utf-8"))
        if isinstance(mapping, dict) and "automatic" in mapping:
            mapping = mapping["automatic"]
        if isinstance(mapping, dict) and "bones" in mapping:
            mapping = mapping["bones"]
        if isinstance(mapping, dict):
            mapping = {
                k: v.get("name", v.get("node")) if isinstance(v, dict) else v
                for k, v in mapping.items()
            }
        idx, self.how = resolve(asset, graph, mapping, skin)
        self.idx = idx
        self.relevant = {k for i in idx.values() for k in (i, *graph.ancestors(i))}
        self.world_rot = {j: rigid(graph.world[j])[0] for j in self.relevant}
        pos = {k: graph.world[j, :3, 3] for k, j in idx.items()}
        across = unit(pos["LeftHip"] - pos["RightHip"]) + unit(
            pos["LeftShoulder"] - pos["RightShoulder"]
        )
        up = unit(pos["Head"] - pos["Hips"])
        if up @ Y > 0.92:
            up = Y
        across = across - up * (across @ up)
        if length(across) < 0.1:
            raise ValueError("No reliable left/right axis in target bind pose")
        x = unit(across)
        front = np.cross(x, up)
        toes = [pos[s + "Toe"] - pos[s + "Ankle"] for s in SIDES if s + "Toe" in pos]
        if toes and np.mean(toes, axis=0) @ front < 0:
            front = -front
        self.basis = np.column_stack([x, up, front])
        self.origin = pos["Hips"] + up * (float(floor) - pos["Hips"] @ up)
        rest = self.rest = {k: (p - pos["Hips"]) @ self.basis for k, p in pos.items()}
        vertices, self.vertices, self.bind_error = samples(asset, graph, idx, skin)
        self.shoes = {}
        self.legs = {}
        for s in SIDES:
            a, b, c = [rest[s + k] for k in ("Hip", "Knee", "Ankle")]
            lengths = self.legs[s] = np.array([length(a - b), length(b - c)])
            if min(lengths) < 1e-6 or any(
                length(rest[s + i] - rest[s + j]) < 1e-6
                for i, j in [("Elbow", "Shoulder"), ("Wrist", "Elbow")]
            ):
                raise ValueError("Target contains zero-length limb segments")
            points = vertices[s]
            if points is not None:
                points = np.einsum("pi,ij->pj", points - pos["Hips"], self.basis)
            self.shoes[s] = shoe(s, points, rest, lengths.sum())
        self.span = float(np.mean([v.sum() for v in self.legs.values()]))
        self.height = float(
            np.mean(
                [
                    self.legs[s].sum()
                    - rest[s + "Hip"][1]
                    - self.shoes[s].markers[0, 1]
                    for s in SIDES
                ]
            )
        )
        if self.bind_error > max(0.005, self.span * 0.01):
            raise ValueError(
                "Target nodes are posed relative to the inverse binds. Export the rig in its bind pose"
            )

    def describe(self):
        return {
            "bones": {
                k: {"node": j, "name": self.graph.name(j), "resolved_by": self.how[k]}
                for k, j in self.idx.items()
            },
            "basis_xyz": self.basis.tolist(),
            "origin": self.origin.tolist(),
            "leg_lengths_m": {k: v.tolist() for k, v in self.legs.items()},
            "hip_height_m": self.height,
            "weighted_vertices": self.vertices,
            "bind_error": self.bind_error,
            "sole": {
                k: {
                    "method": v.method,
                    "markers_m": v.markers.tolist(),
                    "samples": len(v.points),
                }
                for k, v in self.shoes.items()
            },
        }
