import argparse
import json
from pathlib import Path

from .model_setup import DEFAULT_MODEL, setup


def main():
    parser = argparse.ArgumentParser(prog="stanceik")
    commands = parser.add_subparsers(dest="command", required=True)
    install = commands.add_parser("setup")
    install.add_argument("--model", type=Path, default=DEFAULT_MODEL)
    app = commands.add_parser("studio")
    app.add_argument("--port", type=int, default=7864)
    convert = commands.add_parser("solve")
    convert.add_argument("input", type=Path)
    convert.add_argument("-o", "--out", type=Path, required=True)
    convert.add_argument("--fps", type=float, default=30)
    convert.add_argument("--max-frames", type=int, default=900)
    convert.add_argument("--focal-px", type=float)
    convert.add_argument("--model", type=Path, default=DEFAULT_MODEL)
    convert.add_argument("--follow-camera", action="store_true")
    convert.add_argument("--assist", type=Path)
    convert.add_argument("--calibration", type=Path)
    convert.add_argument("--camera-names", nargs=2, default=["1", "2"])
    convert.add_argument("--offset-s", type=float, default=0.0)
    convert.add_argument("--prior", type=Path)
    convert.add_argument("--cast", action="store_true")
    retarget = commands.add_parser("retarget")
    retarget.add_argument("source", type=Path)
    retarget.add_argument("target", type=Path)
    retarget.add_argument("-o", "--out", type=Path, required=True)
    retarget.add_argument("--map", type=Path)
    retarget.add_argument("--contacts", default="auto")
    retarget.add_argument("--stride", type=float, default=1.0)
    retarget.add_argument("--in-place", action="store_true", default=None)
    retarget.add_argument("--root-node")
    args = parser.parse_args()
    try:
        if args.command == "setup":
            print(setup(args.model))
        elif args.command == "retarget":
            from stance_retarget import retarget as transfer

            stats = transfer(
                args.source,
                args.target,
                args.out,
                mapping=args.map,
                contacts=args.contacts,
                stride=args.stride,
                in_place=args.in_place,
                root_node=args.root_node,
            )
            print(
                json.dumps(
                    {k: stats[k] for k in ("output", "frames", "duration_s", "export")},
                    indent=2,
                )
            )
        elif args.command == "studio":
            if not 1024 <= args.port <= 65535:
                parser.error("port")
            from .serve import serve

            serve(args.port)
        else:
            from .workflow import process

            calibration = None
            if args.calibration:
                from .fusion import load_calibration

                calibration = (
                    load_calibration(args.calibration, *args.camera_names)
                    if args.calibration.suffix.lower() == ".toml"
                    else json.loads(args.calibration.read_bytes())
                )
            r = process(
                args.input,
                args.out,
                fps=args.fps,
                max_frames=args.max_frames,
                focal_px=args.focal_px,
                model=args.model,
                assist=args.assist,
                calibration=calibration,
                offset_s=args.offset_s,
                prior=args.prior,
                follow_camera=args.follow_camera,
            )
            if args.cast:
                from .cast import bake

                bake(args.out)
            print(
                json.dumps(
                    {
                        k: r[k]
                        for k in (
                            "source",
                            "fps",
                            "measured_on",
                            "before",
                            "motion",
                            "follow_camera",
                        )
                        if k in r
                    },
                    indent=2,
                )
            )
    except (ValueError, RuntimeError, OSError, ImportError, KeyError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
