"""StanceIK clip decoding, fixed-rate resampling, support event recovery."""

from __future__ import annotations
from dataclasses import dataclass, replace
import json
from pathlib import Path
import re
import numpy as np

from .gltf import Asset
from .math3 import I, axis_rotation, length, mv, qmatrix, quats, runs, slerp

SIDES = ("Left", "Right")
MARKERS = tuple(s + m for s in SIDES for m in ("Heel", "Toe"))
PARENTS = {
    "Hips": None,
    "Spine": "Hips",
    "Chest": "Spine",
    "Neck": "Chest",
    "Head": "Neck",
}
for side in SIDES:
    for k, p in [
        ("Shoulder", "Chest"),
        ("Elbow", side + "Shoulder"),
        ("Wrist", side + "Elbow"),
        ("Hip", "Hips"),
        ("Knee", side + "Hip"),
        ("Ankle", side + "Knee"),
        ("Toe", side + "Ankle"),
        ("Heel", side + "Ankle"),
    ]:
        PARENTS[side + k] = p


@dataclass
class Clip:
    time: np.ndarray
    offsets: dict
    rotations: dict  # world space, matrices
    points: dict
    contacts: np.ndarray
    support_source: str
    ground: float
    looping: bool = False
    in_place: bool = False
    trajectory: str = "hips"

    def periodic(self):
        """Three strides to solve seamlessly through a cyclic boundary."""
        step = self.points["Hips"][-1] - self.points["Hips"][0]
        t = self.time

        def tile(x, shift=0):
            return np.concatenate((x[:-1] - shift, x, x[1:] + shift))

        return replace(
            self,
            time=tile(t, t[-1]),
            rotations={k: tile(v) for k, v in self.rotations.items()},
            points={k: tile(v, step) for k, v in self.points.items()},
            contacts=np.concatenate(
                (self.contacts[:-1], self.contacts, self.contacts[1:])
            ),
        )

    def leg(self, side):
        return sum(float(length(self.offsets[side + j])) for j in ("Knee", "Ankle"))

    @property
    def span(self):
        return 0.5 * (self.leg("Left") + self.leg("Right"))


def resample(t, y, dest, rotation=False, step=False):
    t = np.asarray(t, float)
    if (
        len(t) != len(y)
        or not len(y)
        or not np.isfinite(y).all()
        or np.any(np.diff(t) <= 0)
    ):
        raise ValueError("Invalid animation samples")
    if len(t) == 1:
        return np.broadcast_to(y[0], (len(dest), *y.shape[1:])).copy()
    if np.array_equal(t, dest):
        return y
    j = np.searchsorted(t, dest, side="right")
    if step:
        return y[np.clip(j - 1, 0, len(t) - 1)]
    j = np.clip(j, 1, len(t) - 1)
    f = np.clip((dest - t[j - 1]) / (t[j] - t[j - 1]), 0.0, 1.0)
    return (
        slerp(y[j - 1], y[j], f)
        if rotation
        else y[j - 1] + f[:, None] * (y[j] - y[j - 1])
    )


def gltf_clip(path, take, paired=True):
    asset = Asset.read(path)
    doc = asset.doc
    names = [n.get("name", "") for n in doc["nodes"]]
    anims = doc.get("animations", [])
    ani = next((a for a in anims if take is None or a.get("name") == take), None)
    if ani is None:
        raise ValueError("No matching source animation")
    offsets = {}
    for bone, parent in PARENTS.items():
        if names.count(bone) != 1:
            raise ValueError(f"Expected one StanceIK joint named {bone}")
        i = names.index(bone)
        if parent and i not in doc["nodes"][names.index(parent)].get("children", []):
            raise ValueError("Wrong source hierarchy at " + bone)
        offsets[bone] = np.asarray(doc["nodes"][i].get("translation", [0, 0, 0]), float)
    data = {}
    for c in ani["channels"]:
        target = c["target"]
        key = (names[target["node"]], target["path"])
        if key[0] not in PARENTS and key[0] != "Root":
            continue
        sam = ani["samplers"][c["sampler"]]
        interp = sam.get("interpolation", "LINEAR")
        if interp not in ("LINEAR", "STEP"):
            raise ValueError("Source must use StanceIK linear quaternion keys")
        data[key] = (
            asset.array(sam["input"]).ravel().astype(float),
            asset.array(sam["output"]).astype(float),
            interp,
        )
    if ("Hips", "translation") not in data:
        raise ValueError("Missing animated Hips translation")
    t = np.unique(np.concatenate([v[0] for v in data.values()]))

    def values(j, path):
        if (j, path) not in data:
            raise ValueError(f"Missing source {path} on {j}")
        x, y, mode = data[j, path]
        return resample(x, y, t, path == "rotation", mode == "STEP")

    local = {j: values(j, "rotation") for j in PARENTS}
    hips = values("Hips", "translation")
    times = t - t[0]
    extras = ani.get("extras", {})
    looping = bool(extras.get("loop", False))
    inplace = bool(extras.get("in_place", False))
    kind = "hips"
    if ("Root", "translation") in data:
        if names.count("Root") != 1 or names.index("Hips") not in doc["nodes"][
            names.index("Root")
        ].get("children", []):
            raise ValueError("StanceIK Root must parent Hips")
        if ("Root", "rotation") in data or ("Root", "scale") in data:
            raise ValueError("Only translational StanceIK root tracks are supported")
        travel = values("Root", "translation")
        kind = "root"
        if inplace:
            delta = np.asarray(extras.get("displacement_m"), float)
            if delta.shape != (3,) or not np.isfinite(delta).all() or times[-1] <= 0:
                raise ValueError("Missing StanceIK in-place displacement metadata")
            travel = times[:, None] / times[-1] * delta
            kind = "linear_cycle" if looping else "estimated_linear_velocity"
            # Full in-place takes discard their non-uniform path. Recover it only
            # from a sibling whose timestamps, pose and displacement all agree.
            other = path.with_name("root.glb")
            if paired and not looping and path.stem == "inplace" and other.is_file():
                try:
                    ot, off, oh, oq, _, _, origin = gltf_clip(other, None, False)
                    if (
                        origin == "root"
                        and np.array_equal(times, ot)
                        and all(
                            np.array_equal(oq[k], local[k])
                            and np.array_equal(off[k], offsets[k])
                            for k in local
                        )
                        and np.allclose(
                            (oh - hips)[-1] - (oh - hips)[0], delta, atol=2e-5
                        )
                    ):
                        travel = oh - hips
                        kind = "matching_root_sibling"
                except (OSError, ValueError, KeyError, IndexError):
                    pass
        hips = hips + travel
    if looping and (
        abs(hips[-1, 1] - hips[0, 1]) > 1e-4
        or any(abs(float(q[0] @ q[-1])) < 0.99999 for q in local.values())
    ):
        raise ValueError("Source marked looping has mismatched end poses")
    return times, offsets, hips, local, looping, inplace, kind


def bvh_clip(path):
    raw = Path(path).read_text(encoding="utf-8-sig")
    header, sep, body = raw.partition("MOTION")
    if not sep:
        raise ValueError("Missing BVH motion section")
    tokens = iter(re.findall(r"[{}]|[^\s{}]+", header))
    channels = []
    offsets = {}

    def expect(word):
        if next(tokens) != word:
            raise ValueError("Expected BVH token " + word)

    def bone(parent):
        name = next(tokens)
        if name not in PARENTS or PARENTS[name] != parent or name in offsets:
            raise ValueError(f"Expected StanceIK BVH hierarchy, got {name}")
        expect("{")
        expect("OFFSET")
        offsets[name] = np.array([float(next(tokens)) for _ in range(3)])
        expect("CHANNELS")
        spec = [next(tokens) for _ in range(int(next(tokens)))]
        channels.append((name, spec))
        for word in tokens:
            if word == "JOINT":
                bone(name)
            elif word == "End":
                expect("Site")
                expect("{")
                expect("OFFSET")
                for _ in range(3):
                    float(next(tokens))
                expect("}")
            elif word == "}":
                return
            else:
                raise ValueError("Unexpected BVH header token " + word)
        raise ValueError("Incomplete BVH hierarchy")

    try:
        expect("HIERARCHY")
        expect("ROOT")
        bone(None)
    except StopIteration as exc:
        raise ValueError("Truncated BVH header") from exc
    header = re.match(
        r"\s*Frames\s*:\s*(\d+)\s*Frame\s+Time\s*:\s*([\d.eE+-]+)\s*", body
    )
    if not header or set(offsets) != set(PARENTS):
        raise ValueError("Invalid StanceIK BVH")
    count = int(header[1])
    dt = float(header[2])
    stride = sum(len(spec) for _, spec in channels)
    if not 2 <= count <= 100000 or not 0 < dt < 5:
        raise ValueError("Invalid BVH sample count or time")
    keys = np.fromstring(body[header.end() :], sep=" ").reshape(count, stride)
    roots = np.tile(offsets["Hips"], (count, 1))
    rotations = {}
    i = 0
    for name, spec in channels:
        mat = np.broadcast_to(I, (count, 3, 3))
        for label in spec:
            axis = "XYZ".index(label[0])
            if label[1:] == "position" and name == "Hips":
                roots[:, axis] += keys[:, i]
            elif label[1:] == "rotation":
                mat = mat @ axis_rotation(axis, np.radians(keys[:, i]))
            else:
                raise ValueError("Unsupported BVH channel " + label)
            i += 1
        rotations[name] = quats(mat)
    return np.arange(count) * dt, offsets, roots, rotations, False, False, "hips"


def detect(points, time, span):
    markers = np.stack([points[k] for k in MARKERS], axis=1)
    floor = float(np.quantile(markers[:, :, 1], 0.03))
    # A marker can remain still while the other end of its shoe pivots.
    speed = length(np.diff(markers, axis=0)) / np.diff(time)[:, None] / span
    edge = speed < 0.31
    mask = (np.vstack([edge, edge[-1]]) | np.vstack([edge[0], edge])) & (
        markers[:, :, 1] < floor + 0.034 * span
    )
    for j in range(4):
        for a, b in runs(~mask[:, j]):
            if a and b < len(time) and time[b] - time[a] < 0.055:
                mask[a:b, j] = True
        for a, b in runs(mask[:, j]):
            if time[b - 1] - time[a] < 0.045:
                mask[a:b, j] = False
    return mask, floor


def support_file(path, t):
    obj = json.loads(path.read_text(encoding="utf-8"))
    times = np.asarray(obj["time"], float)
    if (
        not (2 <= len(times) <= 200000)
        or not np.isfinite(times).all()
        or np.any(np.diff(times) <= 0)
    ):
        raise ValueError("Invalid contact timeline")
    times = times - times[0]
    if abs(t[-1] - times[-1]) > max(0.002, 0.5 * np.median(np.diff(times))):
        raise ValueError("Contact report duration differs from motion clip")
    intervals = obj["diagnostics"]["contact_intervals"]
    flags = np.zeros((len(times), 4), bool)
    for i, k in enumerate(MARKERS):
        for start, end in intervals[k]:
            if not 0 <= start < end <= len(times):
                raise ValueError("Out of range contact interval")
            flags[start:end, i] = True
    return flags[np.searchsorted((times[1:] + times[:-1]) * 0.5, t)]


def load_clip(path, *, contacts="auto", fps=None, take=None):
    path = Path(path)
    if path.stat().st_size > 512 * 1024**2:
        raise ValueError("Source too large")
    if path.suffix.lower() == ".bvh":
        time, offsets, root, local, looping, inplace, trajectory = bvh_clip(path)
    else:
        time, offsets, root, local, looping, inplace, trajectory = gltf_clip(path, take)
    if (
        not 2 <= len(time) <= 100000
        or not np.isfinite(time).all()
        or not 0 < time[-1] <= 3600
    ):
        raise ValueError("Invalid motion time range")
    if not np.isfinite(root).all() or not all(
        np.isfinite(a).all() for a in offsets.values()
    ):
        raise ValueError("Invalid source joint data")
    if fps is not None:
        if not 1 <= fps <= 240 or time[-1] * fps >= 100000:
            raise ValueError("Unsupported frame rate or resampled length")
        t = np.linspace(0, time[-1], max(2, round(time[-1] * fps) + 1))
        local = {k: resample(time, q, t, True) for k, q in local.items()}
        root = resample(time, root, t)
        time = t
    rotations = {}
    points = {}
    for name, parent in PARENTS.items():
        r = qmatrix(local[name])
        rotations[name] = rotations[parent] @ r if parent else r
        points[name] = (
            points[parent] + mv(rotations[parent], offsets[name]) if parent else root
        )
    clip = Clip(
        time,
        offsets,
        rotations,
        points,
        None,
        "inferred",
        0.0,
        looping,
        inplace,
        trajectory,
    )
    if clip.span < 1e-5:
        raise ValueError("Degenerate source legs")
    if looping:
        clip.contacts = np.zeros((len(time), 4), bool)
        full = clip.periodic()
        padded, floor = detect(full.points, full.time, clip.span)
        flags = padded[len(time) - 1 : 2 * len(time) - 1].copy()
    else:
        flags, floor = detect(points, time, clip.span)
    default = path.with_name("report.json")
    supplied = contacts not in ("auto", "infer", None)
    if supplied or (
        contacts == "auto"
        and path.stem in ("motion", "root", "inplace")
        and default.is_file()
    ):
        try:
            flags = support_file(Path(contacts) if supplied else default, time)
            clip.support_source = "explicit_report" if supplied else "adjacent_report"
        except (ValueError, IndexError, TypeError, KeyError, OSError) as exc:
            if supplied:
                raise ValueError(
                    "Invalid specified contact report: " + str(exc)
                ) from exc
            clip.support_source = "inferred_invalid_sidecar"
    if looping and not np.array_equal(flags[0], flags[-1]):
        raise ValueError("Loop contact flags must agree across the seam")
    clip.contacts = flags
    support = np.stack([points[k][:, 1] for k in MARKERS], axis=1)
    clip.ground = float(np.median(support[flags])) if flags.any() else floor
    return clip
