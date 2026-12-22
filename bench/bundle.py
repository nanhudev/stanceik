"""Build an attributed motion pack from the original capture and solved takes."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED, ZipInfo

from stance_retarget.gltf import Asset
from stanceik.cast import RIGS
from .gallery import ARTICLE, SOURCE, sidecar
from .gameplay import LABELS, measure, packets

ROOT = Path(__file__).resolve().parents[1]


def encode(data):
    return (
        json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    ).encode("utf-8")


def files(stride):
    yield from ("before.bvh", "motion.bvh", "report.json", "cast.json", "game.json")
    yield from ("before.glb", "motion.glb", "root.glb", "inplace.glb")
    if stride:
        yield from ("cycle.glb", "loop.glb")
    for actor in RIGS:
        for mode in ("before", "inplace", "motion", "loop"):
            if mode == "loop" and not stride:
                continue
            for ext in ("glb", "json"):
                yield f"{actor}_{mode}.{ext}"


def build(source, assets, dst):
    if sha256(source.read_bytes()).hexdigest() != LABELS["sha256"]:
        raise ValueError("source digest")
    reference = list(packets(source))
    results = {m: measure(assets / m) for m in ("fixed", "follow")}
    credits = {
        k: LABELS[k]
        for k in (
            "credit",
            "origin",
            "sha256",
            "license",
            "license_url",
            "license_evidence",
        )
    }
    credits.update(
        article=ARTICLE,
        solver=SOURCE,
        derived=["pose", "motion", "contact estimates", "rig retargeting"],
    )
    digests = {}
    manifest = []
    with ZipFile(dst, "x") as archive:

        def put(name, data):
            if name in digests:
                raise ValueError("duplicate file")
            record = ZipInfo(name, (2026, 12, 22, 0, 0, 0))
            record.create_system = 3
            record.external_attr = 0o100644 << 16
            archive.writestr(record, data, compress_type=ZIP_DEFLATED, compresslevel=6)
            digests[name] = sha256(data).hexdigest()

        for i, (title, (a, b)) in enumerate(LABELS["splits"].items(), 1):
            key = f"{i:02d}"
            if list(packets(assets / (key + ".mp4"))) != reference[a:b]:
                raise ValueError("frame mismatch")
            take = assets / "follow" / key
            report = json.loads((take / "report.json").read_text(encoding="utf-8"))
            if not report["follow_camera"]["applied"] or report["source"] != "video":
                raise ValueError("expected follow-camera capture")
            metadata = dict(credits, source_frames=[a, b], source_fps=LABELS["fps"])
            loop = bool(report["stride"])
            manifest.append(dict(id=key, take=title, source_frames=[a, b], loop=loop))
            for f in files(loop):
                path = take / f
                if path.is_symlink():
                    raise ValueError("symbolic link")
                if f.endswith(".glb"):
                    model = Asset.read(path)
                    model.doc.setdefault("extras", {})["motion_source"] = metadata
                    data = model.as_glb()
                elif f.endswith(".json") and f.startswith(
                    tuple(name + "_" for name in RIGS)
                ):
                    original = path.with_suffix(".glb")
                    info = json.loads(path.read_text(encoding="utf-8"))
                    data = encode(
                        sidecar(
                            info,
                            original,
                            digests["takes/" + key + "/" + original.name],
                            metadata,
                        )
                    )
                elif f == "report.json":
                    data = encode(
                        dict(
                            report,
                            credits=metadata,
                            benchmark={
                                m: r["clips"][key]["high_medium"]
                                for m, r in results.items()
                            },
                        )
                    )
                else:
                    data = path.read_bytes()
                put("takes/" + key + "/" + f, data)
        for file in (
            "LICENSE",
            "godot/project.godot",
            "godot/stride.gd",
            "godot/verify.gd",
        ):
            put("StanceIK/" + file, (ROOT / file).read_bytes())
        put("results.json", encode(results))
        put(
            "attribution.json",
            encode(
                dict(
                    credits=credits,
                    experimental=True,
                    video_included=False,
                    reference_distance=False,
                    metrics_reference="inferred visual contact",
                    takes=manifest,
                )
            ),
        )
        put(
            "SHA256SUMS",
            "".join(f"{d}  {f}\n" for f, d in digests.items()).encode("utf-8"),
        )
    with ZipFile(dst) as archive:
        if len(archive.namelist()) != len(digests) or any(
            sha256(archive.read(k)).hexdigest() != d for k, d in digests.items()
        ):
            raise ValueError("archive mismatch")
    return sha256(dst.read_bytes()).hexdigest()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for name in ("source", "assets", "archive"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    print(build(args.source, args.assets, args.archive))
