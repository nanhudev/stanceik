#!/usr/bin/env python3
"""Stage original demo bytes and exact approved UI tokens for offline Godot packaging."""

import hashlib
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT.parent
DEMO = APP / "stanceik" / "viewer" / "demo"
DEST = ROOT / "assets"
TOKENS = (
    "testTrack",
    "mesh",
    "speed",
    "slideSpeed",
    "contact",
    "time",
    "pause",
    "play",
    "reset",
    "controls",
    "marker",
    "view",
    "follow",
    "top",
    "trails",
    "loop",
    "avatar",
    "original",
    "footPlant",
    "diagnostics",
    "on",
    "off",
    "leftFoot",
    "rightFoot",
    "front",
    "next",
    "previous",
    "input",
    "duration",
    "errorInput",
    "replay",
    "travel",
    "timing",
    "floor",
    "baseline",
    "close",
    "progress",
    "camera",
)


def stage():
    DEST.mkdir(exist_ok=True)
    game = json.loads((DEMO / "game.json").read_text())["stride"]
    labels = (APP / "ui" / "copy.js").read_text(encoding="utf-8").split("zh: {")[0]
    labels = dict(re.findall(r"^\s*(\w+):\s*'([^'\n]+)'", labels, flags=re.M))
    (DEST / "labels.json").write_text(
        json.dumps({k: labels[k] for k in TOKENS if k in labels}, indent=2) + "\n"
    )
    manifest = {}
    for key, stem in [
        ("scout", "scout_loop"),
        ("hauler", "hauler_loop"),
        ("original", "loop"),
    ]:
        data = (DEMO / (stem + ".glb")).read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        # .bin prevents the editor/exporter from replacing source GLBs with packed scenes.
        (DEST / (key + ".bin")).write_bytes(data)
        if key == "original":
            meta = {"game": game, "sha256": digest}
        else:
            report = json.loads((DEMO / (stem + ".json")).read_text())
            if digest != report["sha256"]:
                raise ValueError("Demo was regenerated during staging")
            meta = {
                k: report[k]
                for k in ("game", "character", "time_s", "contact_intervals", "sha256")
            }
        (DEST / (key + ".json")).write_text(json.dumps(meta, indent=2) + "\n")
        manifest[key] = {"source": stem + ".glb", "sha256": digest, "bytes": len(data)}
    (ROOT / "results").mkdir(exist_ok=True)
    (ROOT / "results" / "inputs.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    stage()
