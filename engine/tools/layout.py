"""Rasterize the measured Godot HUD draw list for the CPU layout check."""

from functools import lru_cache
import json
from pathlib import Path
import sys

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
TMP = ROOT / ".local"
name = Path(sys.argv[1]).name
frame = json.loads((TMP / (name + ".json")).read_text())
width, height = int(frame["w"]), int(frame["h"])
k = min(width / frame["stage"][0], height / frame["stage"][1]) * 3
img = Image.open(TMP / (name + ".world.png")).convert("RGB")
canvas = img.resize((width * 3, height * 3), Image.Resampling.LANCZOS)
draw = ImageDraw.Draw(canvas, "RGBA")


@lru_cache(None)
def font(sz):
    return ImageFont.truetype(str(TMP / "hud-font.bin"), sz)


def unit(x):
    return round(k * x)


def scaled(v):
    return tuple(unit(q) for q in v)


for op, *a in frame["hud"]:
    if op == "box":
        rect = scaled(a[:4])
        outline = None if a[6].endswith("00") else "#" + a[6]
        draw.rounded_rectangle(
            rect, radius=unit(a[4]), fill="#" + a[5], outline=outline, width=unit(a[7])
        )
    elif op == "disk":
        x, y, r = a[:3]
        draw.ellipse(scaled([x - r, y - r, x + r, y + r]), fill="#" + a[3])
    elif op == "arc":
        x, y, r, lo, hi, c, w = a
        r += w * 0.5
        draw.arc(
            scaled([x - r, y - r, x + r, y + r]), lo, hi, fill="#" + c, width=unit(w)
        )
    elif op == "line":
        draw.line(scaled(a[:4]), fill="#" + a[4], width=unit(a[5]))
    elif op == "poly":
        draw.polygon(scaled(a[0]), fill="#" + a[1])
    elif op == "text":
        text, x, y, size, c, align = a
        draw.text(
            scaled([x, y]),
            text,
            font=font(unit(size)),
            fill="#" + c,
            anchor={0: "mm", 1: "rm", -1: "lm"}[align],
        )
out = TMP / (name + ".layout.png")
canvas.resize((width, height), Image.Resampling.LANCZOS).save(out)
print(out)
