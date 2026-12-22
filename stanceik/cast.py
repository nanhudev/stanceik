"""Bind a solved take to the two included original game rigs."""

from pathlib import Path
import json
from stance_retarget import retarget

RIGS = ("scout", "hauler")
ASSETS = Path(__file__).resolve().parent / "characters"
MODES = ("motion", "before", "inplace", "loop")


def bake(folder):
    folder = Path(folder)
    manifest = {}
    for key in RIGS:
        character = ASSETS / (key + ".glb")
        for mode in MODES:
            take = folder / ((mode if mode != "inplace" else "motion") + ".glb")
            if not take.is_file():
                continue
            dest = folder / (key + "_" + mode + ".glb")
            stats = retarget(
                take,
                character,
                dest,
                use_ik=mode != "before",
                name=mode,
                in_place=mode in ("inplace", "loop"),
                tolerance_mm=0.22,
            )
            if mode == "motion":
                ch = stats["character"]
                manifest[key] = dict(
                    bones={k: v["name"] for k, v in ch["bones"].items()},
                    basis=ch["basis_xyz"],
                    hip_height_m=ch["hip_height_m"],
                    soles={s: r["markers_m"] for s, r in ch["sole"].items()},
                )
    (folder / "cast.json").write_text(
        json.dumps(manifest, indent=2, allow_nan=False) + "\n"
    )
    return manifest
