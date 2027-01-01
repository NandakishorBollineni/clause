"""Render the intake review as an image, for proof in reports and for the demo storyboard."""
import json
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

DEV = "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Regular.ttf"
LAT = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
LATB = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"


def font(path, size):
    return ImageFont.truetype(path, size)


def pick(text, size):
    """Use the Devanagari face when the line contains Devanagari, so nothing renders as tofu."""
    if any("\u0900" <= ch <= "\u097f" for ch in text):
        return font(DEV, size)
    return font(LAT, size)


def render(summary_path: str, out_path: str) -> None:
    data = json.load(open(summary_path, encoding="utf-8"))
    W, H = 1400, 940
    img = Image.new("RGB", (W, H), "#fbfaf7")
    d = ImageDraw.Draw(img)
    ink, muted, accent, warn = "#1b1b1b", "#6b6b6b", "#14532d", "#9a3412"

    d.rectangle([0, 0, W, 96], fill="#14532d")
    d.text((36, 26), "Clause  ·  intake review", font=font(LATB, 34), fill="white")
    d.text((36, 66), "NFBS · National Family Benefit Scheme · India", font=font(LAT, 18), fill="#d9f0e2")

    y = 130
    d.text((36, y), "What she said", font=font(LATB, 22), fill=muted); y += 34
    d.text((36, y), data["transcript"], font=font(DEV, 26), fill=ink); y += 42
    d.text((36, y), f"“{data['translation']}”", font=pick(data["translation"], 20), fill=muted); y += 50

    d.text((36, y), "Facts to confirm", font=font(LATB, 22), fill=muted); y += 34
    d.line([36, y, W - 36, y], fill="#dcdcd6", width=2); y += 14
    for f in data["fields"]:
        conf = f"{f['confidence']:.2f}" if f["confidence"] is not None else "—"
        value = "not stated" if f["value"] is None else str(f["value"]).lower() if isinstance(f["value"], bool) else str(f["value"])
        colour = warn if f["value"] is None and f["required"] else ink
        tag = "required" if f["required"] else "optional"
        d.text((36, y), f["label_en"], font=font(LAT, 20), fill=ink)
        d.text((700, y), value, font=font(LATB, 20), fill=colour)
        d.text((880, y), conf, font=font(LAT, 18), fill=muted)
        d.text((960, y), tag, font=font(LAT, 16), fill=muted)
        if f["quote"]:
            d.text((36, y + 26), f"“{f['quote']}”", font=pick(f["quote"], 18), fill=muted)
            y += 58
        else:
            y += 40

    y += 6
    d.line([36, y, W - 36, y], fill="#dcdcd6", width=2); y += 18
    waiting = ", ".join(data.get("unconfirmed") or [])
    absent = ", ".join(data.get("missing") or [])
    if waiting:
        d.text((36, y), f"Waiting for your confirmation: {waiting}", font=font(LATB, 21), fill="#1d4ed8"); y += 30
    if absent:
        d.text((36, y), f"Needed but not stated: {absent}", font=font(LATB, 21), fill=warn); y += 30
    if not waiting and not absent:
        d.text((36, y), "Nothing outstanding", font=font(LATB, 21), fill=ink); y += 30
    y += 6
    for q in data["questions"][:3]:
        line = f"-  {q}"
        d.text((36, y), line, font=pick(line, 19), fill=ink); y += 28
    d.text((36, H - 34), "Nothing is decided here. The rules only run on confirmed facts.",
           font=font(LAT, 16), fill=muted)
    img.save(out_path)
    print("saved", out_path)


if __name__ == "__main__":
    render(sys.argv[1], sys.argv[2])
