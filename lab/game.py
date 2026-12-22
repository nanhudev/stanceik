"""Convert CC0 Quaternius / KinemIQ game clips to motion-only training sequences."""

import argparse
import hashlib
import json
from pathlib import Path
import struct
from zipfile import ZipFile
import numpy as np
from scipy.spatial.transform import Rotation, Slerp
from scipy.interpolate import interp1d

ARCHIVE = "https://github.com/Kinemiq/free-game-animations/releases/download/v1.0/KinemIQ_Free_Animations_CC0_GLB.zip"
DIGEST = "64ca5ab4a92c9da079c5e88ca509391b0a58a24ccf2a1307b16e2f0fc6b23ffc"
NAMES = ["Hips", "Spine", "Chest", "Neck", "Head"]
NAMES += [
    side + j for side in ["Left", "Right"] for j in ["Shoulder", "Elbow", "Wrist"]
]
NAMES += [
    side + j
    for side in ["Left", "Right"]
    for j in ["Hip", "Knee", "Ankle", "Toe", "Heel"]
]


def decode(data):
    assert data[:4] == b"glTF"
    length = struct.unpack_from("<I", data, 12)[0]
    doc = json.loads(data[20 : 20 + length])
    start = 28 + length

    def read(index):
        a = doc["accessors"][index]
        v = doc["bufferViews"][a["bufferView"]]
        assert a["componentType"] == 5126
        n = {"SCALAR": 1, "VEC3": 3, "VEC4": 4}[a["type"]]
        offset = start + v.get("byteOffset", 0) + a.get("byteOffset", 0)
        return np.ndarray(
            (a["count"], n),
            dtype="<f4",
            buffer=data,
            offset=offset,
            strides=(v.get("byteStride", 4 * n), 4),
        ).astype(float)

    anim = doc["animations"][0]
    tracks = {}
    duration = 0
    for c in anim["channels"]:
        s = anim["samplers"][c["sampler"]]
        assert s.get("interpolation", "LINEAR") == "LINEAR"
        time = read(s["input"]).ravel()
        duration = max(duration, float(time[-1]))
        tracks[c["target"]["node"], c["target"]["path"]] = (time, read(s["output"]))
    t = np.linspace(0, duration, round(30 * duration) + 1)

    def value(i, k, default):
        if (i, k) not in tracks:
            return np.tile(doc["nodes"][i].get(k, default), (len(t), 1))
        source, values = tracks[i, k]
        if len(source) == 1:
            return np.tile(values, (len(t), 1))
        sample = t.clip(source[0], source[-1])
        if k == "rotation":
            return Slerp(source, Rotation.from_quat(values))(sample).as_quat()
        return interp1d(source, values, axis=0)(sample)

    pos = {}

    def apply(i, origin, parent):
        node = doc["nodes"][i]
        current = (
            origin + (parent @ value(i, "translation", [0, 0, 0])[:, :, None])[:, :, 0]
        )
        rot = Rotation.from_quat(value(i, "rotation", [0, 0, 0, 1])).as_matrix()
        axes = (parent @ rot) * value(i, "scale", [1, 1, 1])[:, None, :]
        pos[node["name"]] = current
        for j in node.get("children", []):
            apply(j, current, axes)

    for root in doc["scenes"][doc.get("scene", 0)]["nodes"]:
        apply(root, np.zeros(3), np.eye(3))
    seq = [pos[x] for x in ["pelvis", "spine_01", "spine_03", "neck_01", "Head"]]
    seq.extend(
        pos[j + "_" + s] for s in ("l", "r") for j in ["upperarm", "lowerarm", "hand"]
    )
    for s in ("l", "r"):
        hip, knee, ankle, ball, toe = [
            pos[j + "_" + s] for j in ["thigh", "calf", "foot", "ball", "ball_leaf"]
        ]
        # This rig has no heel marker. The virtual heel is excluded from training targets.
        heel = ball - 1.9 * (toe - ball)
        seq.extend([hip, knee, ankle, toe, heel])
    data = np.stack(seq, axis=1)
    assert data.shape == (len(t), 21, 3) and np.isfinite(data).all()
    return t, data.astype(np.float32)


def convert(src: Path, out: Path):
    if hashlib.sha256(src.read_bytes()).hexdigest() != DIGEST:
        raise ValueError("archive_integrity")
    out.mkdir(exist_ok=True, parents=True)
    rows = []
    with ZipFile(src) as z:
        for path in sorted(z.namelist()):
            if not path.startswith("GLB/") or not path.endswith(".glb"):
                continue
            name = Path(path).stem
            t, p = decode(z.read(path))
            np.savez_compressed(out / (name + ".npz"), t=t, P=p, names=NAMES, fps=30.0)
            rows.append(dict(clip=name, frames=len(t), t_seconds=t[-1]))
    (out / "index.json").write_text(
        json.dumps(
            dict(
                source=ARCHIVE,
                sha256=DIGEST,
                authors=["Quaternius", "KinemIQ"],
                license="CC0-1.0",
                clips=rows,
            ),
            indent=2,
        )
        + "\n"
    )
    print(
        len(rows),
        sum(r["frames"] for r in rows),
        round(sum(r["t_seconds"] for r in rows), 2),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    convert(args.source, args.out)
