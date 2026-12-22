"""Read local glTF data and append animation without round-tripping the skin."""

from __future__ import annotations
import base64
from dataclasses import dataclass
import json
from pathlib import Path
import struct
from urllib.parse import unquote, urlsplit

import numpy as np

from .math3 import qmatrix, quats

TYPES = {5120: "i1", 5121: "u1", 5122: "<i2", 5123: "<u2", 5125: "<u4", 5126: "<f4"}
DIM = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}
LIMIT = 512 * 1024**2


def pad(buf, byte=b"\0"):
    return buf + byte * ((-len(buf)) % 4)


def pack(tree, binary):
    data = pad(json.dumps(tree, allow_nan=False, separators=(",", ":")).encode(), b" ")
    blob = pad(bytes(binary))
    return (
        struct.pack(
            "<4sIIII", b"glTF", 2, 28 + len(data) + len(blob), len(data), 0x4E4F534A
        )
        + data
        + struct.pack("<II", len(blob), 0x004E4942)
        + blob
    )


def resource(folder, uri):
    if uri.startswith("data:"):
        head, text = uri.split(",", 1)
        if not head.endswith(";base64") or len(text) > LIMIT * 1.4:
            raise ValueError("Expected bounded base64 data URI")
        return base64.b64decode(text, validate=True)
    parsed = urlsplit(uri)
    if parsed.scheme or parsed.netloc or parsed.query or parsed.fragment:
        raise ValueError("Only local, relative glTF resources are supported")
    p = (folder / unquote(parsed.path)).resolve()
    if folder not in p.parents or not p.is_file() or p.stat().st_size > LIMIT:
        raise ValueError("External resource must be a file inside the target directory")
    return p.read_bytes()


class Asset:
    def __init__(self, tree, binary):
        self.doc = tree
        self.blob = bytearray(binary)

    @classmethod
    def read(cls, path):
        path = Path(path).resolve()
        if path.stat().st_size > LIMIT:
            raise ValueError("Asset exceeds 512 MiB")
        raw = path.read_bytes()
        payload = None
        if raw[:4] == b"glTF":
            _, version, total, n, tag = struct.unpack_from("<4sIIII", raw)
            if (
                version != 2
                or len(raw) != total
                or tag != 0x4E4F534A
                or n > 64 * 1024**2
            ):
                raise ValueError("Invalid glTF 2.0 container")
            tree = json.loads(raw[20 : 20 + n])
            if 20 + n < len(raw):
                count, kind = struct.unpack_from("<II", raw, 20 + n)
                if kind != 0x004E4942 or count + 28 + n != len(raw):
                    raise ValueError("Expected one BIN chunk")
                payload = raw[28 + n :]
        else:
            tree = json.loads(raw.decode("utf-8-sig"))
        if tree.get("asset", {}).get("version") != "2.0":
            raise ValueError("glTF 2.0 required")
        blocked = {
            "KHR_draco_mesh_compression",
            "EXT_meshopt_compression",
            "KHR_meshopt_compression",
        }
        if blocked.intersection(tree.get("extensionsUsed", [])):
            raise ValueError("Decompress mesh geometry before retargeting")
        binary = bytearray()
        starts = []
        for i, b in enumerate(tree["buffers"]):
            data = (
                resource(path.parent, b["uri"])
                if "uri" in b
                else payload
                if i == 0
                else None
            )
            if (
                data is None
                or not 0 <= b["byteLength"] <= len(data)
                or len(binary) + len(data) > LIMIT
            ):
                raise ValueError("Missing, truncated or oversize glTF buffer")
            starts.append(len(binary))
            binary.extend(pad(data[: b["byteLength"]]))
        for view in tree["bufferViews"]:
            b = view["buffer"]
            offset = view.get("byteOffset", 0)
            if (
                b < 0
                or offset < 0
                or offset + view["byteLength"] > tree["buffers"][b]["byteLength"]
            ):
                raise ValueError("Invalid glTF buffer view")
            view.update(buffer=0, byteOffset=starts[b] + offset)
        for image in tree.get("images", []):
            if "uri" in image:
                data = resource(path.parent, image.pop("uri"))
                if len(data) + len(binary) > LIMIT:
                    raise ValueError("Embedded GLB exceeds 512 MiB")
                mime = next(
                    (
                        m
                        for sig, m in [
                            (b"\x89PNG", "image/png"),
                            (b"\xff\xd8", "image/jpeg"),
                            (b"RIFF", "image/webp"),
                            (b"\xabKTX 20", "image/ktx2"),
                        ]
                        if data.startswith(sig)
                    ),
                    None,
                )
                if not mime:
                    raise ValueError("Unsupported local image format")
                image.update(bufferView=len(tree["bufferViews"]), mimeType=mime)
                tree["bufferViews"].append(
                    {"buffer": 0, "byteOffset": len(binary), "byteLength": len(data)}
                )
                binary.extend(pad(data))
        tree["buffers"] = [{"byteLength": len(binary)}]
        return cls(tree, binary)

    def _rows(self, view_id, rel, count, width, component):
        view = self.doc["bufferViews"][view_id]
        dtype = np.dtype(TYPES[component])
        nbytes = dtype.itemsize * width
        stride = view.get("byteStride", nbytes)
        if (
            min(view_id, rel) < 0
            or not 0 < count <= 20_000_000
            or stride < nbytes
            or rel + (count - 1) * stride + nbytes > view["byteLength"]
        ):
            raise ValueError("Accessor outside buffer view")
        return np.ndarray(
            (count, width),
            dtype,
            self.blob,
            view.get("byteOffset", 0) + rel,
            strides=(stride, dtype.itemsize),
        ).copy()

    def array(self, index):
        a = self.doc["accessors"][index]
        n, d, kind = a["count"], DIM[a["type"]], a["componentType"]
        if not 0 < n <= 20_000_000 or n * d > 40_000_000:
            raise ValueError("Oversize accessor")
        arr = (
            self._rows(a["bufferView"], a.get("byteOffset", 0), n, d, kind)
            if "bufferView" in a
            else np.zeros((n, d), dtype=TYPES[kind])
        )
        if "sparse" in a:
            sp = a["sparse"]
            ids, vals = sp["indices"], sp["values"]
            ix = self._rows(
                ids["bufferView"],
                ids.get("byteOffset", 0),
                sp["count"],
                1,
                ids["componentType"],
            ).ravel()
            arr[ix] = self._rows(
                vals["bufferView"], vals.get("byteOffset", 0), sp["count"], d, kind
            )
        if a.get("normalized"):
            arr = np.maximum(-1.0, arr.astype(float) / np.iinfo(arr.dtype).max)
        if not np.isfinite(arr).all():
            raise ValueError("Non-finite accessor")
        return arr

    def append(self, data, shape, bounds=False, dtype="<f4", target=None):
        data = np.ascontiguousarray(data, dtype=dtype)
        if not np.isfinite(data).all():
            raise ValueError("Non-finite export")
        raw = data.tobytes()
        views = self.doc.setdefault("bufferViews", [])
        acc = self.doc.setdefault("accessors", [])
        record = {"buffer": 0, "byteOffset": len(self.blob), "byteLength": len(raw)}
        if target is not None:
            record["target"] = target
        a = {
            "componentType": {"<f4": 5126, "<u2": 5123, "<u4": 5125}[dtype],
            "type": shape,
            "bufferView": len(views),
            "count": len(data),
        }
        if bounds:
            cols = data.reshape(len(data), -1)
            a.update(min=cols.min(0).tolist(), max=cols.max(0).tolist())
        views.append(record)
        acc.append(a)
        self.blob.extend(pad(raw))
        return len(acc) - 1

    def as_glb(self):
        self.doc["buffers"] = [{"byteLength": len(self.blob)}]
        return pack(self.doc, self.blob)

    def animate(self, time, channels, name, keep=False):
        if np.any(np.diff(time.astype("f4")) <= 0):
            raise ValueError("Timestamps collapse at float32 precision")
        clip = {"name": name, "channels": [], "samplers": []}
        animations = self.doc.get("animations", []) if keep else []
        if any(a.get("name") == name for a in animations):
            raise ValueError("Clip name is already in target")
        ts = self.append(time, "SCALAR", True)
        for (idx, path), curve in sorted(channels.items()):
            if len(curve) != len(time):
                raise ValueError("Inconsistent animation length")
            node = self.doc["nodes"][idx]
            if "matrix" in node:
                m = matrix(node)
                r, s = rigid(m)
                node.pop("matrix")
                node.update(
                    translation=m[:3, 3].tolist(),
                    rotation=quats(r)[0].tolist(),
                    scale=[s] * 3,
                )
            out = self.append(curve, "VEC4" if path == "rotation" else "VEC3")
            clip["channels"].append(
                {
                    "sampler": len(clip["samplers"]),
                    "target": {"node": idx, "path": path},
                }
            )
            clip["samplers"].append(
                {"input": ts, "output": out, "interpolation": "LINEAR"}
            )
        self.doc["animations"] = [*animations, clip]


def matrix(node):
    if "matrix" in node:
        return np.array(node["matrix"], float).reshape(4, 4).T
    result = np.eye(4)
    result[:3, :3] = qmatrix(node.get("rotation", [0, 0, 0, 1])) * np.asarray(
        node.get("scale", [1, 1, 1])
    )
    result[:3, 3] = node.get("translation", [0, 0, 0])
    return result


def rigid(m):
    a = m[:3, :3]
    scale = float(np.linalg.norm(a) / np.sqrt(3))
    if (
        scale < 1e-10
        or not np.isfinite(m).all()
        or np.linalg.det(a) <= 0
        or not np.allclose(a.T @ a / scale**2, np.eye(3), atol=2e-4)
    ):
        raise ValueError(
            "Apply mirrored or non-uniform armature scale and shear before export"
        )
    return a / scale, scale


@dataclass
class Graph:
    nodes: list
    parent: list
    order: list
    local: np.ndarray
    world: np.ndarray

    @classmethod
    def read(cls, doc):
        nodes = doc["nodes"]
        parent = [-1] * len(nodes)
        for i, node in enumerate(nodes):
            for j in node.get("children", []):
                if not 0 <= j < len(nodes) or parent[j] != -1:
                    raise ValueError("Invalid or multiply parented target node")
                parent[j] = i
        order = [j for j, p in enumerate(parent) if p < 0]
        local = np.stack([matrix(n) for n in nodes])
        world = local.copy()
        for i in order:
            for j in nodes[i].get("children", []):
                world[j] = world[i] @ local[j]
                order.append(j)
        if len(order) != len(nodes):
            raise ValueError("Cycle in scene graph")
        return cls(nodes, parent, order, local, world)

    def ancestors(self, i):
        while self.parent[i] >= 0:
            i = self.parent[i]
            yield i

    def name(self, i):
        return self.nodes[i].get("name", f"node_{i}")
