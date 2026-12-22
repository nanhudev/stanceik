"""Validate and stage the v0.2.0 built-ins and the two follow-camera loop sets."""
from hashlib import sha256
import json
import math
from pathlib import Path
import re
import struct
import zipfile

HERE = Path(__file__).resolve().parent
SOURCE_SHA = "c24b6e134f19aee2cb4c010a2f3da64cd60f63d16228751a822366a2c2e3515c"
TEM = json.loads((HERE / "templates.json").read_text(encoding="utf-8"))
ACTORS = ("scout", "hauler", "original")
TAKES = {"06": [750, 900], "08": [1050, 1200]}
CREDIT_LINK = "https://github.com/nanhudev/stanceik/blob/v0.2.0/docs/gameplay.md"
ORIGIN_SHA = "081976260cd6aba61f28721c1128f69bbc6b2606d05bf74abd29165cd56c454f"
PRIVATE = re.compile(rb"(?i)(file://|/(?:users|home|private|volumes|tmp|root|var/folders)/|[a-z]:[\\/]+users[\\/]|-----begin [^-\n]*private key)")


def check(ok, reason):
    if not ok:
        raise ValueError(reason)


def sha(data):
    return sha256(data).hexdigest()


def portable(data):
    check(not PRIVATE.search(data), "local path or private metadata in input")


def dumps(data):
    return json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n"


def unpack(archive, stage):
    check(archive.stat().st_size == 667680 and sha(archive.read_bytes()) == SOURCE_SHA,
          "expected the published StanceIK-Godot-v0.2.0.zip")
    with zipfile.ZipFile(archive) as z:
        z.extractall(stage)
    return stage / "engine"


def files_for(take, actor):
    if take == "walk":
        return f"{actor}.bin", f"{actor}.json"
    if actor == "original":
        return "loop.glb", "report.json"
    return f"{actor}_loop.glb", f"{actor}_loop.json"


def parse_pair(take, actor, glb, side):
    key = take + "/" + actor
    check(len(glb) >= 28 and len(glb) <= 16_777_216 and len(side) <= 1_048_576, key+" size")
    magic, version, length, n, tag = struct.unpack_from("<4sIII4s", glb)
    check((magic, version, length, tag) == (b"glTF", 2, len(glb), b"JSON") and
          n % 4 == 0 and n + 28 <= length, key+" GLB header")
    size, kind = struct.unpack_from("<I4s", glb, n+20)
    check(kind == b"BIN\x00" and n+28+size == length, key+" binary chunk")
    portable(glb[20:n+20])
    portable(side)
    doc = json.loads(glb[20:n+20])
    report = json.loads(side)
    check(len(doc["buffers"]) == 1 and not any("uri" in o for k in ("buffers","images")
          for o in doc.get(k, [])), key+" must be embedded")
    check(len(doc["animations"]) == 1 and len(doc["skins"]) == 1, key+" skeleton/animation")
    action = doc["animations"][0]
    game = action["extras"]
    paired = report.get("game", report.get("stride"))
    check(game.get("loop") is True and game.get("in_place") is True and isinstance(paired,dict),
          key+" in-place loop required")
    for field in ("duration_s", "step_events", "displacement_m", "contacts", "times"):
        check(game.get(field) == paired.get(field), key+" GLB/JSON mismatch in "+field)
    duration = float(game["duration_s"])
    v = game["displacement_m"]
    distance = math.hypot(v[0],v[2])
    steps = game["step_events"]
    check(.12 < duration < 12 and .025 < distance/duration < 12, key+" stride range")
    check(len(steps)==2 and {s["foot"] for s in steps}=={"Left","Right"} and
          0 <= steps[0]["time_s"] < steps[1]["time_s"] < duration, key+" contact sequence")
    if "sha256" in report:
        check(report["sha256"] == sha(glb), key+" sidecar digest")
    if take != "walk":
        credits = report["credits"]
        check(credits["sha256"] == ORIGIN_SHA and credits["source_frames"] == TAKES[take] and
              credits["license"] == "CC-BY-4.0" and "Benjamin Jillich" in credits["credit"],
              key+" credit or take identity")
        check(credits["license_url"] == "https://creativecommons.org/licenses/by/4.0/" and
              credits["article"] == "https://docs.o3de.org/blog/posts/blog-motionmatching/",
              key+" credit URLs")
        if actor != "original":
            check(report.get("target")==actor+".glb" and report.get("sha256")==sha(glb) and
                  report.get("output")==actor+"_loop.glb", key+" retarget identity")
    return {"glb":files_for(take, actor)[0], "json":files_for(take, actor)[1],
            "glb_sha256":sha(glb), "json_sha256":sha(side), "glb_bytes":len(glb), "json_bytes":len(side),
            "bones":len(doc["skins"][0]["joints"]), "duration_s":duration, "distance_m":distance,
            "native_m_s":distance/duration, "events":steps}, report.get("credits")


def catalog(project, gallery):
    records, credits = {}, {}
    assets = project / "assets"
    for take in ("walk", *TAKES):
        folder = assets if take=="walk" else gallery/"examples"/take/"follow"
        records[take] = {}
        for actor in ACTORS:
            binary, metadata = (folder/f for f in files_for(take, actor))
            check(binary.is_file() and metadata.is_file(), "missing pair "+take+"/"+actor)
            check(binary.stat().st_size <= 16_777_216 and metadata.stat().st_size <= 1_048_576, "oversize pair")
            glb, side = binary.read_bytes(), metadata.read_bytes()
            info, credit = parse_pair(take, actor, glb, side)
            records[take][actor] = info
            if take != "walk":
                check(credits.setdefault(take,credit) == credit, "different credits between paired actors")
                # Godot imports files ending in .glb in the editor. Keep the exact raw bytes instead.
                (assets/f"{take}_{actor}.bin").write_bytes(glb)
                (assets/f"{take}_{actor}.json").write_bytes(side)
        original = records[take]["original"]
        for pair in records[take].values():
            check(abs(pair["duration_s"]-original["duration_s"])<1e-5 and
                  all(a["foot"]==b["foot"] and abs(a["time_s"]-b["time_s"])<1e-5
                      for a,b in zip(pair["events"], original["events"])), take+" timing differs between actors")
    return records, credits
