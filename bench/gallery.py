"""Package a pinned, attributed gameplay subset separately from the standard wheel."""

from pathlib import Path
from hashlib import sha256
import argparse
import json
import shutil
from .gameplay import LABELS, measure, packets
from stanceik.cast import RIGS
from stance_retarget.gltf import Asset

GALLERY = ("06", "08", "10")
ARTICLE = "https://docs.o3de.org/blog/posts/blog-motionmatching/"
SOURCE = "https://github.com/nanhudev/stanceik"
VIEWER = Path(__file__).resolve().parents[1] / "stanceik" / "viewer"


def write(out, obj):
    out.write_text(
        json.dumps(obj, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        + "\n",
        encoding="utf-8",
    )


def sidecar(report, original, annotated_hash, metadata):
    # Adding GLB attribution changes file bytes. Preserve the binding between
    # each character animation and the contact metadata read by the engine.
    if (
        report.get("format") != "stance-retarget/1"
        or report.get("output") != original.name
        or report.get("sha256") != sha256(original.read_bytes()).hexdigest()
    ):
        raise ValueError("retarget sidecar mismatch")
    return dict(report, sha256=annotated_hash, credits=metadata)


def build(source, assets, site):
    if not (VIEWER / "app.js").is_file():
        raise ValueError("build first")
    if sha256(source.read_bytes()).hexdigest() != LABELS["sha256"]:
        raise ValueError("source digest")
    if site.exists():
        raise FileExistsError(site)
    reference = list(packets(source))
    results = {mode: measure(assets / mode) for mode in ("fixed", "follow")}
    shutil.copytree(VIEWER, site, ignore=shutil.ignore_patterns(".DS_Store"))
    (site / ".nojekyll").touch()
    html = site / "index.html"
    text = html.read_text(encoding="utf-8")
    if "<html " not in text:
        raise ValueError("gallery_template")
    html.write_text(text.replace("<html ", "<html data-gameplay ", 1), encoding="utf-8")
    dest = site / "examples"
    dest.mkdir()
    attribution = {
        k: LABELS[k]
        for k in (
            "origin",
            "sha256",
            "credit",
            "license",
            "license_url",
            "license_evidence",
            "change",
        )
    }
    attribution.update(
        article=ARTICLE,
        derived=["pose_observations", "estimated_camera", "motion", "analysis"],
        solver=SOURCE,
    )
    entries = {}
    for name in GALLERY:
        filepath = assets / (name + ".mp4")
        title, (start, stop) = list(LABELS["splits"].items())[int(name) - 1]
        if list(packets(filepath)) != reference[start:stop]:
            raise ValueError("unexpected video data")
        target = dest / name
        target.mkdir()
        shutil.copyfile(filepath, target / "clip.mp4")
        entries[name] = {
            "id": name,
            "frames": [start, stop],
            "name": title,
            "video_sha256": sha256(filepath.read_bytes()).hexdigest(),
        }
        for mode in ("fixed", "follow"):
            out = target / mode
            out.mkdir()
            take = assets / mode / name
            report = json.loads((take / "report.json").read_text())
            if report["source"] != "video":
                raise ValueError("expected capture")
            cast = json.loads((take / "cast.json").read_text())
            if sorted(cast) != sorted(RIGS):
                raise ValueError("missing cast")
            files = [
                "before.bvh",
                "motion.bvh",
                "report.json",
                "game.json",
                "track.json",
                "cast.json",
            ]
            files += [n + ".glb" for n in ("motion", "before", "inplace", "root")]
            if report["stride"]:
                files += ["cycle.glb", "loop.glb"]
            if report.get("follow_camera", {}).get("applied"):
                files.append("observed.json")
            for actor in RIGS:
                files += [
                    actor + "_" + n + ".glb"
                    for n in ["before", "motion", "inplace"]
                    + (["loop"] if report["stride"] else [])
                ]
                files.extend(
                    actor + "_" + mode + ".json"
                    for mode in (
                        ["before", "motion", "inplace"]
                        + (["loop"] if report["stride"] else [])
                    )
                )
            for f in files:
                if f.endswith(".json"):
                    data = json.loads((take / f).read_text())
                    metadata = dict(**attribution, source_frames=[start, stop])
                    if f.startswith(tuple(key + "_" for key in RIGS)):
                        original = (take / f).with_suffix(".glb")
                        data = sidecar(
                            data,
                            original,
                            sha256((out / original.name).read_bytes()).hexdigest(),
                            metadata,
                        )
                    elif f != "cast.json":
                        data["credits"] = metadata
                    if f == "report.json":
                        data["benchmark"] = {
                            m: r["clips"][name]["high_medium"]
                            for m, r in results.items()
                        }
                    write(out / f, data)
                elif f.endswith(".glb"):
                    model = Asset.read(take / f)
                    model.doc.setdefault("extras", {})["motion_source"] = dict(
                        **attribution, source_frames=[start, stop]
                    )
                    (out / f).write_bytes(model.as_glb())
                else:
                    shutil.copyfile(take / f, out / f)
    write(dest / "credits.json", dict(attribution, clips=entries))
    write(dest / "results.json", results)
    return site


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("source", type=Path)
    p.add_argument("assets", type=Path)
    p.add_argument("site", type=Path)
    build(**vars(p.parse_args()))
