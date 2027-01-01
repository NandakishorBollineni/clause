"""Extract a clause's exact text and per-line highlight boxes from a PDF page.

Usage: python3 extract_clause.py <pdf> <page> "<start phrase>" "<end phrase>"
Prints JSON: {"page":n,"quote":"...","boxes":[[x0,y0,x1,y1],...],"lines":[...]}
Boxes are PDF user-space points, origin bottom-left, matching pdftotext -bbox output.
"""
import json, re, subprocess, sys
import xml.etree.ElementTree as ET


def page_words(pdf, page, xmin=None):
    import tempfile, os
    fd, tmp = tempfile.mkstemp(suffix=".xml")
    os.close(fd)
    try:
        subprocess.run(["pdftotext", "-f", str(page), "-l", str(page), "-bbox", pdf, tmp],
                       capture_output=True, text=True, check=True)
        with open(tmp, "r", encoding="utf-8") as fh:
            xml = fh.read()
    finally:
        os.unlink(tmp)
    root = ET.fromstring(xml)
    words = []
    for w in (e for e in root.iter() if str(e.tag).lower().endswith("word")):
        if xmin is not None and float(w.get("xMin")) < xmin:
            continue
        words.append({
            "x0": float(w.get("xMin")), "y0": float(w.get("yMin")),
            "x1": float(w.get("xMax")), "y1": float(w.get("yMax")),
            "text": (w.text or "").strip(),
        })
    return words


def group_lines(words, tol=2.5):
    lines = []
    for w in sorted(words, key=lambda w: (round(w["y0"], 1), w["x0"])):
        if lines and abs(w["y0"] - lines[-1]["y0"]) <= tol:
            lines[-1]["words"].append(w)
        else:
            lines.append({"y0": w["y0"], "words": [w]})
    for ln in lines:
        ln["words"].sort(key=lambda w: w["x0"])
        ln["text"] = " ".join(w["text"] for w in ln["words"])
        ln["x0"] = min(w["x0"] for w in ln["words"])
        ln["x1"] = max(w["x1"] for w in ln["words"])
        ln["y1"] = max(w["y1"] for w in ln["words"])
    return lines


def norm(s):
    return re.sub(r"\s+", " ", s).strip().lower()


def extract(pdf, page, start, end, xmin=None):
    lines = group_lines(page_words(pdf, page, xmin=xmin))
    joined = norm(" ".join(l["text"] for l in lines))
    s, e = norm(start), norm(end)
    if s not in joined:
        raise SystemExit(f"start phrase not found on page {page}: {start!r}")
    if e not in joined:
        raise SystemExit(f"end phrase not found on page {page}: {end!r}")
    # locate line indices covering the span
    acc, start_i, end_i = "", None, None
    for i, ln in enumerate(lines):
        acc = norm(acc + " " + ln["text"])
        if start_i is None and s in acc:
            start_i = i
        if start_i is not None and e in acc and e.split()[0] in norm(ln["text"] + " " + " ".join(l["text"] for l in lines[max(0, i - 1):i + 1])):
            end_i = i
            break
    if start_i is None or end_i is None:
        raise SystemExit("could not bound the span across lines")
    span = lines[start_i:end_i + 1]
    quote = " ".join(l["text"] for l in span)
    boxes = [[round(l["x0"], 2), round(l["y0"], 2), round(l["x1"], 2), round(l["y1"], 2)] for l in span]
    return {"page": page, "quote": quote, "boxes": boxes, "lines": [l["text"] for l in span]}


if __name__ == "__main__":
    pdf, page, start, end = sys.argv[1], int(sys.argv[2]), sys.argv[3], sys.argv[4]
    xmin = float(sys.argv[5]) if len(sys.argv) > 5 else None
    print(json.dumps(extract(pdf, page, start, end, xmin), ensure_ascii=False, indent=2))
