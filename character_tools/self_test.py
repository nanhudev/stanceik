"""Build original assets and verify both the file data and evaluated Blender skin."""

from __future__ import annotations
import hashlib
import json
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import zlib

import numpy as np

from blender_audit import audit, empty, import_pair
from fixtures import build
from stance_retarget import inspect_target, retarget
from stance_retarget.gltf import Asset
from stance_retarget.math3 import length
from stance_retarget.motion import load_clip
from stance_retarget.rig import Character, HUMAN


def find_demo(path=None):
    here = Path(__file__).resolve().parent
    choices = (
        [Path(path).expanduser().resolve()]
        if path
        else [
            base / "viewer" / "demo"
            for base in (
                here.parent / "stanceik",
                here.parent,
                here.parent / "app" / "stanceik",
                here / "stanceik",
            )
        ]
    )
    for directory in choices:
        if all(
            (directory / name).is_file()
            for name in ("motion.glb", "motion.bvh", "report.json")
        ):
            return directory
    raise ValueError(
        "Pass --demo-dir pointing to the StanceIK motion.glb, motion.bvh and report.json folder"
    )


def require(value, message):
    if not value:
        raise RuntimeError("Retarget self-test failed: " + message)


def write(path, obj):
    path.write_text(json.dumps(obj, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def compare_clips(clip, other):
    require(np.allclose(clip.time, other.time, atol=2e-6), "source sample times")
    return max(float(length(x - other.points[k]).max()) for k, x in clip.points.items())


def compare_sources(demo):
    glb = load_clip(demo / "motion.glb")
    bvh = load_clip(demo / "motion.bvh")
    inferred = load_clip(demo / "motion.glb", contacts="infer")
    report = {
        "samples": len(glb.time),
        "duration_s": float(glb.time[-1]),
        "support_samples": int(glb.contacts.sum()),
        "contact_mismatches_inferred_vs_sidecar": int(
            np.sum(inferred.contacts != glb.contacts)
        ),
        "bvh_vs_glb_peak_joint_error_mm": 1000 * compare_clips(glb, bvh),
        "source_legs_m": glb.span,
        "input_sha256": {
            name: hashlib.sha256((demo / name).read_bytes()).hexdigest()
            for name in [
                "motion.glb",
                "motion.bvh",
                "report.json",
                "inplace.glb",
                "root.glb",
                "loop.glb",
                "cycle.glb",
            ]
            if (demo / name).is_file()
        },
    }
    require(report["bvh_vs_glb_peak_joint_error_mm"] < 0.02, "GLB/BVH joint parity")
    require(
        glb.contacts.any() and np.array_equal(glb.contacts, bvh.contacts),
        "GLB/BVH contact parity",
    )
    require(np.allclose(np.diff(glb.time), 1 / 30, atol=2e-6), "fixture must be 30 Hz")
    for name in ("root", "inplace"):
        path = demo / (name + ".glb")
        if path.is_file():
            clip = load_clip(path)
            error = compare_clips(glb, clip) * 1000
            report[name + "_vs_motion_peak_joint_error_mm"] = error
            require(error < 0.02, "split travel " + name)
    return report


def check_loop(demo, folder, character, model, work):
    if not (demo / "loop.glb").is_file():
        return {"skipped": "No StanceIK loop in demo folder"}
    dest = folder / (character + "_loop.glb")
    result = retarget(demo / "loop.glb", model, dest, name="Stride", contacts="infer")
    asset = Asset.read(dest)
    anim = asset.doc["animations"][0]
    worst = 0.0
    offset = 0.0
    for c in anim["channels"]:
        sampler = anim["samplers"][c["sampler"]]
        x = asset.array(sampler["output"]).astype(float)
        if c["target"]["path"] == "rotation":
            q = x[[0, -1]]
            q /= length(q)[:, None]
            worst = max(
                worst,
                float(np.degrees(2 * np.arccos(np.clip(abs(q[0] @ q[1]), 0.0, 1.0)))),
            )
        else:
            offset = max(offset, float(length(x[-1] - x[0])))
    require(worst < 0.001 and offset < 1e-6, "in-place loop seam")
    require(
        result["motion_mode"] == "in_place" and anim["extras"]["loop"], "loop metadata"
    )
    require(
        result["export"]["including_half_frames"]["maximum_marker_excursion_mm"] < 0.4,
        "loop drift",
    )
    # Package both game actions and re-import the result, including the NLA
    # stashed action. This also tests appending to an existing animation set.
    package = folder / (character + "_game.glb")
    retarget(
        demo / "loop.glb",
        folder / (character + "_walk.glb"),
        package,
        keep=True,
        name="Stride",
    )
    game = Asset.read(package)
    require(
        [anim["name"] for anim in game.doc["animations"]] == ["Walk", "Stride"],
        "game actions",
    )
    empty()
    arm, _ = import_pair(package)
    import bpy

    names = sorted(a.name for a in bpy.data.actions)
    require(len(names) == 2 and arm.animation_data is not None, "game action re-import")
    summary = {
        "game_glb": package.name,
        "blender_actions": names,
        "angle_error_deg": worst,
        "translation_error_mm": 1000 * offset,
        "displacement_m": result["game"]["displacement_m"],
        "duration_s": result["duration_s"],
    }
    if (demo / "cycle.glb").is_file():
        cycle = retarget(
            demo / "cycle.glb",
            model,
            work / (character + "_cycle.glb"),
            root_node="Root",
        )
        require(
            np.allclose(
                cycle["game"]["displacement_m"], summary["displacement_m"], atol=1e-5
            ),
            "cycle/loop stride parity",
        )
        summary["cycle_stride_agrees"] = True
    return summary


def humanoid_test(demo, model, work):
    # Isolate the metadata parser. These are name-obscured versions of our
    # procedural rig with just the two humanoid dictionaries, not full avatars.
    counts = {}
    for extension in ["VRM", "VRMC_vrm"]:
        a = Asset.read(model)
        rig = Character(a)
        slots = {
            key: rig.idx[role]
            for key, role in HUMAN.items()
            if role in rig.idx and key != "upperChest"
        }
        for i, node in enumerate(a.doc["nodes"]):
            node["name"] = f"opaque_{i}"
        data = (
            [{"bone": k, "node": v} for k, v in slots.items()]
            if extension == "VRM"
            else {k: {"node": v} for k, v in slots.items()}
        )
        a.doc.setdefault("extensions", {})[extension] = {
            "humanoid": {"humanBones": data}
        }
        a.doc.setdefault("extensionsUsed", []).append(extension)
        opaque = work / (extension + ".vrm")
        opaque.write_bytes(a.as_glb())
        path = work / (extension + ".glb")
        r = retarget(
            demo / "motion.bvh",
            opaque,
            path,
            fps=24,
            skin=0,
            contacts="infer",
            in_place=True,
        )
        bones = r["character"]["bones"]
        require(
            all(
                b["resolved_by"] == "humanoid" and b["node"] == rig.idx[k]
                for k, b in bones.items()
            )
            and len(bones) == len(rig.idx),
            "humanoid resolution " + extension,
        )
        require(
            Asset.read(path).doc["extensions"][extension]
            == a.doc["extensions"][extension],
            "retained humanoid metadata",
        )
        counts[extension] = len(bones)
    return counts


def test_local_gltf(demo, model, mapping, work):
    # A local JSON+BIN target with an original two-colour PNG and a real UV set.
    a = Asset.read(model)
    prim = a.doc["meshes"][0]["primitives"][0]
    xy = a.array(prim["attributes"]["POSITION"])[:, :2]
    uv = (xy - xy.min(0)) / np.maximum(np.ptp(xy, axis=0), 1e-6)
    prim["attributes"]["TEXCOORD_0"] = a.append(uv, "VEC2", target=34962)

    def chunk(tag, value):
        return (
            struct.pack(">I", len(value))
            + tag
            + value
            + struct.pack(">I", zlib.crc32(tag + value))
        )

    png = (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", 2, 1, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(bytes([0, 243, 145, 88, 38, 128, 198])))
        + chunk(b"IEND", b"")
    )
    (work / "paint.png").write_bytes(png)
    a.doc["images"] = [{"uri": "paint.png"}]
    a.doc["textures"] = [{"source": 0}]
    pbr = a.doc["materials"][prim["material"]]["pbrMetallicRoughness"]
    pbr["baseColorTexture"] = {"index": 0}
    (work / "mesh.bin").write_bytes(a.blob)
    a.doc["buffers"] = [{"uri": "mesh.bin", "byteLength": len(a.blob)}]
    write(work / "rig.gltf", a.doc)
    r = retarget(
        demo / "motion.glb",
        work / "rig.gltf",
        work / "painted.glb",
        mapping=mapping,
        contacts=demo / "report.json",
        name="First",
        floor=0.12,
    )
    require(
        all(x["resolved_by"] == "explicit" for x in r["character"]["bones"].values()),
        "explicit map",
    )
    retarget(
        demo / "motion.bvh",
        work / "painted.glb",
        work / "more.glb",
        keep=True,
        name="Second",
        stride=0.88,
    )
    b = Asset.read(work / "more.glb")
    view = b.doc["bufferViews"][b.doc["images"][0]["bufferView"]]
    index = view["byteOffset"]
    require(b.blob[index : index + view["byteLength"]] == png, "local texture bytes")
    require(
        [x["name"] for x in b.doc["animations"]] == ["First", "Second"],
        "preserving clips",
    )
    require(
        b.doc["meshes"] == a.doc["meshes"] and b.doc["skins"] == a.doc["skins"],
        "mesh and skin data",
    )
    return {
        "explicit_bones": len(r["character"]["bones"]),
        "texture_bytes": len(png),
        "clips": 2,
    }


def test_failures(demo, model, work):
    a = Asset.read(model)
    tests = []

    def fails(label, call):
        try:
            call()
        except (ValueError, FileExistsError):
            tests.append(label)
        else:
            raise RuntimeError("Unexpected success for " + label)

    a.doc["nodes"][a.doc["scenes"][0]["nodes"][0]]["scale"] = [1.0, 1.7, 1.0]
    fails("non_uniform_scale", lambda: Character(a))
    fails(
        "wrong_ancestry",
        lambda: Character(
            Asset.read(model),
            {"RightWrist": "mixamorig:LeftHand", "LeftWrist": "mixamorig:RightHand"},
        ),
    )
    fails(
        "duplicate_bones",
        lambda: Character(
            Asset.read(model),
            {"LeftKnee": "mixamorig:LeftUpLeg", "LeftHip": "mixamorig:LeftUpLeg"},
        ),
    )
    fails(
        "input_clobber", lambda: retarget(demo / "motion.glb", model, model, force=True)
    )
    sentinel = work / "exists.glb"
    sentinel.write_bytes(b"preserve")
    fails("output_clobber", lambda: retarget(demo / "motion.glb", model, sentinel))
    require(sentinel.read_bytes() == b"preserve", "existing output protection")
    return tests


def check(folder, demo_dir=None):
    demo = find_demo(demo_dir)
    folder = Path(folder).resolve()
    if folder.exists() and (not folder.is_dir() or any(folder.iterdir())):
        raise FileExistsError("Use a new or empty self-test directory")
    folder.mkdir(parents=True, exist_ok=True)
    result = {"source": compare_sources(demo), "cases": {}}
    with TemporaryDirectory(dir=folder, prefix=".test-") as tmp:
        work = Path(tmp)
        for heavy in [False, True]:
            name = build(folder, heavy)
            model = folder / (name + ".glb")
            target = folder / (name + ".blend") if heavy else model
            source = demo / ("motion.bvh" if heavy else "motion.glb")
            clip = load_clip(source)
            mapping = folder / (name + "_map.json")
            info = inspect_target(model)["automatic"]
            write(mapping, {k: v["name"] for k, v in info["bones"].items()})
            require(len(info["bones"]) == 19, "auto-mapped skeleton")
            mode = {"root_node": "Root"} if heavy else {}
            dest = folder / (name + "_walk.glb")
            r = retarget(source, target, dest, name="Walk", **mode)
            require(r["original_buffer_prefix_preserved"], "skin preservation")
            require(
                all(
                    v["method"] == "weighted_skin"
                    for v in r["character"]["sole"].values()
                ),
                "sole geometry",
            )
            require(
                not any(r["solve"]["unreachable_support_frames"].values()),
                "unreachable contact",
            )
            require(
                r["export"]["max_leg_length_error_mm"] < 0.01, "bone length changes"
            )
            require(
                r["export"]["min_adjacent_quaternion_dot"] > 0.85, "large rotation jump"
            )
            require(
                r["export"]["including_half_frames"]["maximum_marker_excursion_mm"]
                < 0.4,
                "interpolated drift",
            )
            # Measure the very same imported rig and travel mode on a fixed grid.
            fixed = retarget(
                source, target, work / (name + "_fixed.glb"), tolerance_mm=0, **mode
            )
            fk_path = work / (name + "_fk.glb")
            fk = retarget(source, target, fk_path, use_ik=False, **mode)
            reference = audit(fk_path, clip, fk)
            actual = audit(dest, clip, r)
            midpoint = audit(dest, clip, r, subdivision=2)
            require(
                midpoint["outsole_heel_toe"]["max_excursion_mm"] < 0.45,
                "60 Hz outsole check",
            )
            require(
                actual["vertices"] == reference["vertices"]
                and actual["multi_weight_vertices"] > 0
                and actual["materials"] == 7
                and actual["joints"] == 25,
                "re-imported skin",
            )
            require(
                actual["outsole_heel_toe"]["max_excursion_mm"] < 0.45
                and actual["peak_stance_height_error_mm"] < 0.45,
                "evaluated Blender foot contacts",
            )
            require(
                actual["outsole_heel_toe"]["slip_cm_s"]
                < reference["outsole_heel_toe"]["slip_cm_s"],
                "Blender slip improvement",
            )
            result["cases"][name] = {
                "source": source.name,
                "target": target.name,
                "walk": dest.name,
                "mode": r["motion_mode"],
                "sha256": r["sha256"],
                "keys": r["frames"],
                "scale": r["solve"]["leg_scale"],
                "travel_m": r["export"]["hip_displacement_m"],
                "leg_m": float(
                    np.mean([sum(x) for x in info["leg_lengths_m"].values()])
                ),
                "fixed_ik_midpoints": fixed["export"]["including_half_frames"],
                "adaptive_ik_midpoints": r["export"]["including_half_frames"],
                "blender_proportional_fk": reference,
                "blender_ik": actual,
                "blender_ik_60hz": midpoint,
                "peak_knee_step_deg_fk": fk["export"]["peak_source_grid_knee_step_deg"],
                "peak_knee_step_deg_ik": r["export"]["peak_source_grid_knee_step_deg"],
                "peak_knee_speed_deg_s_ik": r["export"]["peak_baked_knee_speed_deg_s"],
                "loop": check_loop(demo, folder, name, model, work),
            }
        require(
            result["cases"]["scout"]["leg_m"] / result["cases"]["hauler"]["leg_m"]
            > 2.0,
            "test rig proportion difference",
        )
        model = folder / "scout.glb"
        result["humanoid_dictionary_fixtures"] = humanoid_test(demo, model, work)
        result["local_gltf"] = test_local_gltf(
            demo, model, folder / "scout_map.json", work
        )
        result["expected_rejections"] = test_failures(demo, model, work)
    require(
        result["source"]["input_sha256"] == compare_sources(demo)["input_sha256"],
        "demo inputs changed during test",
    )
    result["passed"] = True
    write(folder / "checks.json", result)
    return result
