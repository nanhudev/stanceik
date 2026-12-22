#!/usr/bin/env python3
"""Offline Godot integration checks. Optional pack, isolated startup and sibling comparison."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results"
LOCAL = ROOT / ".local"
DEFAULT = shutil.which("godot") or shutil.which("godot4")
DEMO = ROOT.parent / "stanceik/viewer/demo"
BASE_FILES = ("project.godot", "arena.tscn", "export_presets.cfg")
RUNTIME = [
    *map(Path, BASE_FILES),
    *sorted(Path("src") / x.name for x in (ROOT / "src").glob("*.gd")),
    *sorted(
        Path("assets") / x.name
        for x in (ROOT / "assets").iterdir()
        if x.suffix in (".json", ".bin")
    ),
]


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def copy_files(source, target, items):
    for name in items:
        (target / name).parent.mkdir(exist_ok=True, parents=True)
        shutil.copyfile(source / name, target / name)


def archive(path):
    entries = RUNTIME + [
        Path("results/inputs.json"),
        Path("LICENSE"),
        Path("README.md"),
        Path("README.zh-CN.md"),
    ]
    for directory in ("tools", "tests", "results", "web"):
        entries.append(Path(directory) / ".gdignore")
        if directory in ("tools", "tests"):
            entries.extend(
                f.relative_to(ROOT)
                for f in (ROOT / directory).iterdir()
                if f.suffix in (".gd", ".py")
            )
    with zipfile.ZipFile(path, "w") as bundle:
        for entry in sorted(entries):
            item = zipfile.ZipInfo(
                "engine/" + entry.as_posix(), (2026, 12, 22, 0, 0, 0)
            )
            item.external_attr = 0o100644 << 16
            bundle.writestr(
                item,
                (ROOT / entry).read_bytes(),
                compress_type=zipfile.ZIP_DEFLATED,
                compresslevel=9,
            )
    with zipfile.ZipFile(path) as bundle:
        if bundle.testzip() is not None:
            raise RuntimeError("ZIP integrity")
    return {"bytes": path.stat().st_size, "files": len(entries), "sha256": sha(path)}


def last_json(output):
    return json.loads(
        next(line for line in reversed(output.splitlines()) if line.startswith("{"))
    )


def check(options, tmp):
    home = tmp / "home"
    home.mkdir()
    env = dict(
        os.environ,
        HOME=str(home),
        CFFIXED_USER_HOME=str(home),
        TMPDIR=str(tmp),
        XDG_CACHE_HOME=str(tmp / "cache"),
        XDG_DATA_HOME=str(tmp / "data"),
        XDG_CONFIG_HOME=str(tmp / "config"),
        PYTHONDONTWRITEBYTECODE="1",
    )
    if not options.godot:
        raise FileNotFoundError("Godot 4.8 (--godot)")
    exe = str(Path(options.godot).expanduser().resolve())

    def run(*args, cwd=ROOT, code=0):
        command = [
            exe,
            "--headless",
            "--disable-crash-handler",
            "--log-file",
            str(tmp / "run.log"),
            *args,
        ]
        p = subprocess.run(
            command,
            cwd=cwd,
            env=env,
            text=True,
            errors="replace",
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=150,
        )
        if p.returncode != code or any(
            prefix in p.stdout for prefix in ("SCRIPT ERROR:", "ERROR:", "WARNING:")
        ):
            raise RuntimeError(
                f"Godot exited {p.returncode} for {args}\n" + p.stdout[-3000:]
            )
        return p.stdout

    def script(name, *params):
        return run(
            "--path",
            str(ROOT),
            "--script",
            "res://tests/" + name + ".gd",
            "--",
            *params,
        )

    manifest = json.loads((OUT / "inputs.json").read_text())
    hashes = {str(p): sha(ROOT / p) for p in RUNTIME}
    result = {"runtime": hashes}
    for key, row in manifest.items():
        if row["sha256"] != hashes[f"assets/{key}.bin"]:
            raise RuntimeError("Stale inputs manifest: " + key)
    if options.reference:
        origin = ROOT.parent / "godot"
        reference = tmp / "reference"
        copy_files(origin, reference, ["project.godot", "stride.gd", "verify.gd"])
        for key, row in manifest.items():
            if sha(DEMO / row["source"]) != row["sha256"]:
                raise RuntimeError("Changed demo: " + key)
        result["reference"] = last_json(
            run(
                "--path",
                str(reference),
                "--script",
                "res://verify.gd",
                "--",
                str(DEMO),
                cwd=reference,
            )
        )
        result["driver_comparison"] = last_json(
            script("reference", str(DEMO), str(reference / "stride.gd"))
        )
        result["reference_script_sha256"] = sha(reference / "stride.gd")
        print("Reference", result["driver_comparison"]["events"], flush=True)
    for name in ("game", "motion"):
        previous = (
            (OUT / (name + ".json")).stat().st_mtime_ns
            if (OUT / (name + ".json")).exists()
            else 0
        )
        script(name)
        path = OUT / (name + ".json")
        loaded = json.loads(path.read_text())
        if path.stat().st_mtime_ns == previous or loaded["failures"]:
            raise RuntimeError(f"Incomplete {name} run")
        count = loaded.get("checks") or sum(
            len(a["paths"]) for a in loaded["actors"].values()
        )
        result["godot"] = loaded["godot"]
        result[name] = {
            "checks" if name == "game" else "paths": count,
            "sha256": sha(path),
        }
        print(name, count, flush=True)
    run("--path", str(ROOT), "--fixed-fps", "60", "--quit-after", "36")
    if options.pack:
        # Export only the runtime inputs, then start with no source tree beside the PCK.
        stage = tmp / "project"
        isolated = tmp / "isolated"
        isolated.mkdir()
        copy_files(ROOT, stage, RUNTIME)
        package = isolated / "arena.pck"
        run("--path", str(stage), "--export-pack", "Web", str(package), cwd=stage)
        main = ("--main-pack", str(package), "--fixed-fps", "120")
        startup = last_json(
            run(
                *main,
                "--quit-after",
                "500",
                "--script",
                str(ROOT / "tests/pack.gd"),
                cwd=isolated,
            )
        )
        for key, row in manifest.items():
            if startup["assets"][key.capitalize()]["sha256"] != row["sha256"]:
                raise RuntimeError("Changed packed model: " + key)
        for key in manifest:
            run(*main, "--quit-after", "30", "--", "--avatar=" + key, cwd=isolated)
        if options.reference:
            for stem in ("loop", "cycle", "scout_loop", "hauler_loop"):
                run(
                    *main,
                    "--quit-after",
                    "30",
                    "--",
                    "--stride",
                    str(DEMO / (stem + ".glb")),
                    cwd=isolated,
                )
        run(
            *main,
            "--quit-after",
            "30",
            "--",
            "--stride",
            str(ROOT / "assets/labels.json"),
            cwd=isolated,
            code=2,
        )
        if list(isolated.iterdir()) != [package]:
            raise RuntimeError("Unexpected dependency beside pack")
        result["pack"] = {
            "preset": "Web",
            "runtime": "headless",
            "browser_tested": False,
            "sha256": sha(package),
            "bytes": package.stat().st_size,
            "play": startup,
        }
        bundle = tmp / "engine.zip"
        result["archive"] = archive(bundle)
        if hashes != {str(p): sha(ROOT / p) for p in RUNTIME}:
            raise RuntimeError("Project changed during export")
        bundle.replace(OUT / "engine.zip")
        package.replace(OUT / "arena.pck")
        print("Packed", result["pack"]["bytes"], "bytes", flush=True)
    (OUT / "check.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--godot", default=os.environ.get("GODOT") or DEFAULT)
    parser.add_argument(
        "--reference",
        action="store_true",
        help="Compare the trusted sibling godot driver",
    )
    parser.add_argument(
        "--pack",
        action="store_true",
        help="Export and test a standalone pack, then archive the source",
    )
    options = parser.parse_args()
    OUT.mkdir(exist_ok=True)
    LOCAL.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=LOCAL) as folder:
        check(options, Path(folder))
