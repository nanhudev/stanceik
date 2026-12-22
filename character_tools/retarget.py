#!/usr/bin/env python3
"""Convert an original StanceIK take to a game-ready skinned GLB."""

import argparse
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
RESULT_PREFIX = "STANCE_RETARGET_RESULT "


def output_json(payload):
    if "bpy" in sys.modules:
        print(
            RESULT_PREFIX + json.dumps(payload, allow_nan=False, separators=(",", ":")),
            flush=True,
        )
    else:
        print(json.dumps(payload, indent=2, allow_nan=False))


def bridge(args):
    binary = (
        os.environ.get("BLENDER_BIN")
        or shutil.which("blender")
        or "/Applications/Blender.app/Contents/MacOS/Blender"
    )
    if not Path(binary).is_file():
        raise SystemExit(
            "Run with NumPy or set BLENDER_BIN to a local Blender executable"
        )
    with TemporaryDirectory(prefix=".blender-", dir=HERE) as workspace:
        env = dict(
            os.environ,
            PYTHONDONTWRITEBYTECODE="1",
            OMP_NUM_THREADS="1",
            OPENBLAS_NUM_THREADS="1",
            VECLIB_MAXIMUM_THREADS="1",
            MKL_NUM_THREADS="1",
        )
        for key in (
            "TMPDIR",
            "XDG_CACHE_HOME",
            "XDG_CONFIG_HOME",
            "BLENDER_USER_RESOURCES",
            "BLENDER_USER_CONFIG",
            "BLENDER_USER_EXTENSIONS",
            "BLENDER_USER_SCRIPTS",
            "BLENDER_USER_DATAFILES",
        ):
            sub = Path(workspace) / key.lower()
            sub.mkdir()
            env[key] = str(sub)
        run = [
            binary,
            "--background",
            "--factory-startup",
            "--disable-autoexec",
            "--offline-mode",
            "-t",
            "2",
            "--python-exit-code",
            "1",
            "--python",
            str(Path(__file__).resolve()),
            "--",
            *args,
        ]
        done = subprocess.run(
            run, env=env, capture_output=True, text=True, errors="replace"
        )
        # Keep Blender's startup and importer logs out of machine-readable stdout.
        records = [
            row for row in done.stdout.splitlines() if row.startswith(RESULT_PREFIX)
        ]
        if done.returncode or not records:
            errors = done.stdout + "\n" + done.stderr
            specific = [
                line for line in errors.splitlines() if "Retarget error:" in line
            ]
            print(specific[-1] if specific else errors[-4096:], file=sys.stderr)
            return done.returncode or 1
        output_json(json.loads(records[-1][len(RESULT_PREFIX) :]))
        return 0


def main():
    inside = "bpy" in sys.modules
    argv = (
        sys.argv[sys.argv.index("--") + 1 :]
        if inside and "--" in sys.argv
        else sys.argv[1:]
    )
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("source", nargs="?", help="StanceIK GLB or BVH clip")
    p.add_argument(
        "target", nargs="?", help="Skinned GLB, local glTF, VRM or trusted .blend"
    )
    p.add_argument(
        "-o", "--output", help="Animated GLB. A JSON report is written beside it"
    )
    p.add_argument(
        "--inspect", metavar="TARGET", help="Print target nodes and auto mapping"
    )
    p.add_argument(
        "--map",
        dest="mapping",
        help="JSON map from StanceIK roles to node names or indices",
    )
    p.add_argument(
        "--contacts", default="auto", help="auto, infer, or StanceIK report.json"
    )
    p.add_argument("--name", default="StanceIK", help="New animation name")
    p.add_argument("--take", help="Named source animation")
    p.add_argument(
        "--fps", type=float, help="Resample instead of preserving source timestamps"
    )
    p.add_argument(
        "--stride", type=float, default=1.0, help="Horizontal travel multiplier"
    )
    p.add_argument(
        "--floor",
        type=float,
        default=0.0,
        help="Ground level in world metres along target up",
    )
    mode = p.add_mutually_exclusive_group()
    mode.add_argument(
        "--in-place",
        action="store_true",
        default=None,
        help="Extract travel into report",
    )
    mode.add_argument(
        "--world",
        dest="in_place",
        action="store_false",
        default=None,
        help="Restore travel on in-place StanceIK takes",
    )
    mode.add_argument(
        "--root-node", help="Split travel onto this existing ancestor of the hips"
    )
    p.add_argument("--armature", help="For .blend scenes containing multiple armatures")
    p.add_argument("--skin", type=int, help="Restrict mapping to a specific glTF skin")
    p.add_argument(
        "--keep", action="store_true", help="Retain existing glTF animations"
    )
    p.add_argument(
        "--no-ik",
        dest="use_ik",
        action="store_false",
        help="Export proportional FK baseline",
    )
    p.add_argument(
        "--tolerance-mm",
        type=float,
        default=0.15,
        help="Adaptive stance interpolation tolerance. 0 keeps only the sampled frames",
    )
    p.add_argument(
        "--force", action="store_true", help="Allow replacement of an existing output"
    )
    p.add_argument(
        "--self-test",
        metavar="NEW_FOLDER",
        help="Build and measure the two original character rigs",
    )
    p.add_argument("--demo-dir", help="StanceIK viewer/demo folder for --self-test")
    args = p.parse_args(argv)
    if args.demo_dir and not args.self_test:
        p.error("--demo-dir applies to --self-test")
    if (
        not args.self_test
        and not args.inspect
        and not all([args.source, args.target, args.output])
    ):
        p.error(
            "Provide SOURCE TARGET -o OUT.glb, --inspect TARGET or --self-test NEW_FOLDER"
        )
    if not inside and (
        args.self_test
        or str(args.inspect or args.target).lower().endswith(".blend")
        or importlib.util.find_spec("numpy") is None
    ):
        return bridge(argv)
    sys.path[:0] = [str(HERE), str(HERE.parent)]
    from stance_retarget import retarget, inspect_target

    if args.self_test:
        from self_test import check

        folder = Path(args.self_test).resolve()
        result = check(folder, args.demo_dir)
        output_json(
            {
                "passed": result["passed"],
                "report": str(folder / "checks.json"),
                "cases": {
                    k: v["blender_ik"]["outsole_heel_toe"]
                    for k, v in result["cases"].items()
                },
            }
        )
    elif args.inspect:
        output_json(
            inspect_target(args.inspect, armature=args.armature, skin=args.skin)
        )
    else:
        options = vars(args)
        del options["self_test"], options["inspect"], options["demo_dir"]
        result = retarget(**options)
        output_json(
            {
                k: result[k]
                for k in (
                    "output",
                    "source_frames",
                    "frames",
                    "duration_s",
                    "motion_mode",
                    "contact_source",
                    "trajectory_source",
                    "warnings",
                    "export",
                )
            }
        )
    return 0


if __name__ == "__main__":
    try:
        status = main()
    except (ValueError, KeyError, IndexError, OSError, RuntimeError) as error:
        print("Retarget error:", error, file=sys.stderr)
        status = 2
    if status:
        raise SystemExit(status)
