"""Offline build of the single-threaded StanceIK v0.2.0 Web arena. No package installs."""
import argparse
import html
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile

sys.dont_write_bytecode = True
from catalog import HERE, TEM, SOURCE_SHA, CREDIT_LINK, unpack, check, catalog, dumps, sha, portable

RUNTIME = ("index.html", "index.js", "index.wasm", "index.pck",
           "index.audio.worklet.js", "index.audio.position.worklet.js")
NOTICES = ("STANCEIK_LICENSE.txt", "GODOT_LICENSE.txt", "GODOT_COPYRIGHT.txt",
           "EMSCRIPTEN_LICENSE.txt", "O3DE_CREDITS.json")
FILES = tuple(sorted((*RUNTIME, *NOTICES)))
VERSION = "4.8.stable.official.6b1d9928d"


def isolated(stage):
    env = os.environ.copy()
    for key, sub in {"HOME": "home", "CFFIXED_USER_HOME": "home", "TMPDIR": "tmp", "TMP": "tmp",
                     "TEMP": "tmp", "XDG_CACHE_HOME": "cache", "XDG_DATA_HOME": "data",
                     "XDG_CONFIG_HOME": "config"}.items():
        (stage / sub).mkdir(exist_ok=True)
        env[key] = str(stage / sub)
    return env


def godot(exe, stage, name, *args):
    cmd = [str(exe), "--headless", "--disable-crash-handler", "--log-file", str(stage/(name+".log")), *map(str,args)]
    res = subprocess.run(cmd, env=isolated(stage), cwd=stage, stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT, encoding="utf-8", errors="replace", timeout=180)
    if res.returncode or "ERROR:" in res.stdout or "SCRIPT ERROR" in res.stdout:
        print(res.stdout[-5000:], file=sys.stderr)
        raise RuntimeError(name+" failed")
    return res.stdout.strip()


def replace(file, pairs):
    s = file.read_text(encoding="utf-8")
    for old, new in pairs:
        check(s.count(old)==1, "unexpected v0.2.0 source in "+file.name)
        s = s.replace(old,new)
    file.write_text(s,encoding="utf-8")


def prepare(project, template, text):
    # The only project being edited is extracted into this build's private staging area.
    stage = project.parent
    src = project/"src"
    (project/"assets/labels_zh.json").write_text(dumps(text["labelsZh"]),encoding="utf-8")
    en = json.loads((project/"assets/labels.json").read_bytes())
    check(en.keys() == text["labelsZh"].keys(), "HUD label sets differ")
    strings = {key:text[key] for key in ("readyEn","readyZh","returnEn","returnZh","sourceEn","sourceZh")}
    for code, words in [("en",en),("zh",text["labelsZh"])]:
        strings[code] = {k:words[k] for k in ("replay","reset","testTrack","contact","loop","progress",
                                            "original","errorInput","duration","travel","pause","play")}
    strings["glyphs"] = "".join(sorted({ch for word in text["labelsZh"].values() for ch in word if ord(ch)>127}))
    shell = (HERE/"shell.html").read_text(encoding="utf-8")
    shell = shell.replace("@COPY@",json.dumps(strings,ensure_ascii=True).replace("<",r"\u003c"))
    shell = shell.replace("@CREDIT@",html.escape(CREDIT_LINK,quote=True))
    (stage/"shell.html").write_text(shell,encoding="utf-8")
    options = project / "export_presets.cfg"
    replace(options, [
        ('custom_template/release=""', 'custom_template/release='+json.dumps(str(template),ensure_ascii=False)),
        ('html/custom_html_shell=""', 'html/custom_html_shell='+json.dumps(str(stage/"shell.html"),ensure_ascii=False)),
        ('html/canvas_resize_policy=2','html/canvas_resize_policy=0')])
    check("variant/thread_support=false" in options.read_text(), "threaded preset")
    replace(project/"arena.tscn", [("src/arena.gd","src/web_arena.gd")])
    shutil.copyfile(HERE/"web_arena.gd",src/"web_arena.gd")
    for name, uid in json.loads((HERE/"uids.json").read_bytes()).items():
        check((src/name[:-4]).is_file() and "/" not in name and name.endswith(".gd.uid"), "script name")
        (src/name).write_text(uid+"\n")
    replace(project/"project.godot", [
        ("max_physics_steps_per_frame=12","max_physics_steps_per_frame=24"),
        ("msaa_3d.web=1","msaa_3d.web=0"), ("size.web=2048","size.web=1024")])
    with (project/"project.godot").open("a") as f:
        f.write("\nlights_and_shadows/directional_shadow/soft_shadow_filter_quality=0\n"
                "[editor]\nexport/convert_text_resources_to_binary=false\n")
    parts = src/"parts.gd"
    s = parts.read_text()
    parts.write_text(s[:s.index("func mesh()")]+(HERE/"web_surfaces.gd.inc").read_text()+
                     "\n\n"+s[s.index("func finish("):])
    replace(src/"paint.gd", [
        ("    var font := ThemeDB.fallback_font",
         "    if _sheet != null and not s.is_empty() and _slots.has(s[0]):\n"
         "        _localized_word(s,p,size_px,color,align)\n        return\n"
         "    var font := ThemeDB.fallback_font"),
        ("var boxes := {}", "var boxes := {}\n\n"+(HERE/"glyphs.gd.inc").read_text(encoding="utf-8"))])
    # Motion keys in these releases include adaptive knots on 1/240 and 1/480 s
    # boundaries. Preserve them through glTF import. The game still ticks at 120 Hz.
    replace(src/"stride.gd", [
        ("roundf(duration * 120.0) / duration", "roundf(duration * 480.0) / duration")])
    # Follow-camera takes use their own cadence. Only steady straight travel bypasses the
    # walk-specific restart brake. Steering, wall braking, stance IK and boost are retained.
    replace(src/"motor.gd", [
        ("var planting := true","var native_rate := false\nvar planting := true"),
        ("var natural := clampf(1.42 / clip.speed, .8, 1.85)",
         "var natural := 1.0 if native_rate else clampf(1.42 / clip.speed, .8, 1.85)"),
        ("    # Reserve knee flexion", "    if native_rate and wants_move and absf(error)<.02 and "
         "absf(_turn_command)<.05 and move_blend>=.999:\n        reach_gain = 1.0\n    # Reserve knee flexion")])
    # No command-line paths or browser drop handler enter the curated catalogue.
    arena = src/"arena.gd"
    s = arena.read_text()
    s = s[:s.index('    if args.has("stride"):')] + s[s.index("    Input.joy_connection_changed.connect"):]
    s = s[:s.index("func _files(")] + s[s.index("func select_actor("):]
    arena.write_text(s)


def check_templates(folder):
    template = folder / TEM["template"]
    check(sha(template.read_bytes())==TEM["sha256"], "single-threaded Godot 4.8 template digest")
    for name, (_, digest) in TEM["notices"].items():
        check(sha((folder/name).read_bytes())==digest,"notice digest "+name)
    return template


def notices(project, dest, template_dir, texts, credits):
    shutil.copyfile(project/"LICENSE",dest/"STANCEIK_LICENSE.txt")
    for f in ("LICENSE.txt","COPYRIGHT.txt"):
        shutil.copyfile(template_dir/f,dest/("GODOT_"+f))
    (dest/"EMSCRIPTEN_LICENSE.txt").write_text("\n\n".join(
        url+"\n\n"+(template_dir/name).read_text(encoding="utf-8")
        for name,(url,_) in TEM["notices"].items() if name not in ("LICENSE.txt","COPYRIGHT.txt")),encoding="utf-8")
    (dest/"O3DE_CREDITS.json").write_text(dumps({
        "sourceEn":texts["sourceEn"],"sourceZh":texts["sourceZh"],"benchmark":CREDIT_LINK,
        "derived":["pose","motion","contact estimates","rig retargeting"],"follow":credits}),encoding="utf-8")


def audit_export(out, project, template):
    index = out/"index.html"
    s = index.read_text(encoding="utf-8")
    check("const threads = false;" in s and "$GODOT" not in s and "@COPY@" not in s, "bad shell")
    m = re.search(r"const config = (\{[^\n]+\});",s)
    config = json.loads(m[1])
    check(config["canvasResizePolicy"]==0 and not config.get("serviceWorker"), "Web export settings")
    check(config["fileSizes"]=={f:(out/f).stat().st_size for f in ("index.pck","index.wasm")}, "stale file sizes")
    config.update(ensureCrossOriginIsolationHeaders=False, godotPoolSize=0, emscriptenPoolSize=0, persistentPaths=[])
    index.write_text(s.replace(m[1],json.dumps(config,separators=(",",":"))),encoding="utf-8")
    with zipfile.ZipFile(template) as bundle:
        for ext in ("wasm","js","audio.worklet.js","audio.position.worklet.js"):
            check(bundle.read("godot."+ext)==(out/("index."+ext)).read_bytes(), "template mismatch "+ext)
    pck = (out/"index.pck").read_bytes()
    check(str(project.parent).encode() not in pck and b"__stanceProbe" not in pck, "unexpected build data")
    assets = list((project/"assets").glob("*.bin")) + list((project/"assets").glob("*.json"))
    check(len(assets)==20,"unexpected assets")
    for asset in assets:
        check(asset.read_bytes() in pck,"changed or missing asset "+asset.name)
    return config


def bundle(out, destination):
    manifest = {}
    with zipfile.ZipFile(destination,"w") as z:
        for name in FILES:
            data = (out/name).read_bytes()
            if name in NOTICES or name in ("index.html","index.pck"):
                portable(data)
            info = zipfile.ZipInfo(name,(2026,12,10,0,0,0))
            info.external_attr = 0o100644 << 16
            z.writestr(info,data,compress_type=zipfile.ZIP_DEFLATED,compresslevel=9)
            manifest[name] = {"sha256":sha(data),"bytes":len(data)}
    return manifest


def build(args, scratch):
    with tempfile.TemporaryDirectory(prefix="godot-",dir=scratch) as tmp:
        stage = Path(tmp)
        template = check_templates(args.templates)
        project = unpack(args.source_zip,stage)
        pairs, credits = catalog(project,args.gallery)
        texts = json.loads((HERE/"web-controls.json").read_bytes())
        prepare(project,template,texts)
        check(godot(args.godot,stage,"version","--version")==VERSION,"expected "+VERSION)
        out = stage/"out"
        out.mkdir()
        godot(args.godot,stage,"export","--path",project,"--export-release","Web",out/"index.html")
        config = audit_export(out,project,template)
        notices(project,out,args.templates,texts,credits)
        archive = stage/"play.zip"
        files = bundle(out,archive)
        release = sha(archive.read_bytes())
        report = {"godot":VERSION,"source_zip_sha256":SOURCE_SHA,"template_sha256":TEM["sha256"],
                  "threads":False,"config":config,"pairs":pairs,"files":files,
                  "archive_sha256":release,"archive_bytes":archive.stat().st_size}
        if args.audit:
            from checks import verify
            from poses import schedule, measure
            plan = schedule(project/"assets",stage/"samples.json")
            godot(args.godot,stage,"audit","--main-pack",out/"index.pck","--script",HERE/"audit.gd",
                  "--quit-after","3","--",stage/"audit.json",stage/"samples.json")
            rows = json.loads((stage/"audit.json").read_bytes())
            for row in rows:
                key = row["asset"]
                row["pose"] = measure(project/"assets"/key,plan[key],row.pop("samples"))
            verify(rows,report,args.results)
        if args.out.exists():
            check(not any(not f.name.startswith(".") and f.name not in FILES for f in args.out.iterdir()),
                  "output contains unrelated files, use a dedicated directory")
        args.out.mkdir(parents=True,exist_ok=True)
        for name in FILES:
            shutil.copyfile(out/name,args.out/name)
        shutil.copyfile(archive,args.results/"play.zip")
        (args.results/"build.json").write_text(dumps(report),encoding="utf-8")
        print("play.zip",report["archive_bytes"],release)
        return release


def linked_index(args):
    index = args.gallery / "index.html"
    check(args.out == args.gallery / "play", "expected --out <gallery>/play")
    check(not index.is_symlink() and index.is_file(), "missing gallery index")
    check(args.results != args.gallery and args.gallery not in args.results.parents, "keep results outside gallery")
    text = index.read_text(encoding="utf-8")
    tag = "<html data-gameplay "
    linked = tag + "data-arena "
    check(text.count(tag) == 1 and 'id="arena"' in text, "refresh the gallery template")
    return index, text if linked in text else text.replace(tag, linked, 1)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for flag in ("source-zip","templates","godot","gallery"):
        p.add_argument("--"+flag,required=True,type=lambda v: Path(v).expanduser().resolve())
    p.add_argument("--out",type=Path,default=Path("play"))
    p.add_argument("--results",type=Path,default=Path("results"))
    p.add_argument("--check",action="store_true",help="verify identical clean exports")
    p.add_argument("--audit",action="store_true",help="exercise the nine rigs in headless Godot")
    p.add_argument("--link",action="store_true",help="enable play links in the adjacent gallery")
    args=p.parse_args()
    args.out=args.out.resolve()
    args.results=args.results.resolve()
    check(args.results!=args.out and args.out not in args.results.parents,"keep results outside release")
    if args.link:
        index, html_text = linked_index(args)
    args.results.mkdir(parents=True,exist_ok=True)
    first=build(args,args.results)
    if args.check:
        args.audit=False
        second=build(args,args.results)
        check(first==second,"clean exports differ")
        (args.results/"rebuild.json").write_text(dumps({"status":"pass","zip_sha256":[first,second]}))
    if args.link:
        index.write_text(html_text, encoding="utf-8")


if __name__=="__main__":
    main()
