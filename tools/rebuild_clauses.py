"""Rebuild highlight boxes so they cover exactly the quoted words and nothing else.

Reads a policy JSON, re-reads the pinned PDF, finds the word sequence that spells the
stored quote, and stores one box per line covering only those words (no bullet glyphs,
no footnote markers, no neighbouring column).
"""
import json
import re
import sys

sys.path.insert(0, "tools")
from extract_clause import page_words  # noqa: E402


def norm_words(text):
    """Tokens used for matching. Single digits and stray full stops are footnote
    markers in this PDF, so they are dropped; real numbers (18, 59, 20,000) survive."""
    toks = re.findall(r"[a-z0-9][a-z0-9'\-\.]*", text.lower())
    return [t for t in toks if not re.fullmatch(r"\d|\.", t)]


def rebuild(policy_path, pdf, xmin=185.0):
    policy = json.load(open(policy_path, encoding="utf-8"))
    for clause in policy["clauses"]:
        clause["quote"] = clause["quote"].replace("\uf0b7", " ").strip()
        words = [w for w in page_words(pdf, clause["page"], xmin=xmin)]
        words.sort(key=lambda w: (round(w["y0"], 1), w["x0"]))
        target = norm_words(clause["quote"])
        seq = [norm_words(w["text"]) for w in words]
        flat, index = [], []
        for i, toks in enumerate(seq):
            for t in toks:
                flat.append(t)
                index.append(i)
        start = None
        for i in range(len(flat) - len(target) + 1):
            if flat[i:i + len(target)] == target:
                start = i
                break
        if start is None:
            raise SystemExit(f"quote not found on page {clause['page']}: {clause['clause_id']}")
        word_ids = sorted({index[i] for i in range(start, start + len(target))})
        picked = [words[i] for i in word_ids]
        lines = {}
        for w in picked:
            key = round(w["y0"], 1)
            lines.setdefault(key, []).append(w)
        boxes, line_texts = [], []
        for key in sorted(lines):
            group = sorted(lines[key], key=lambda w: w["x0"])
            boxes.append([round(min(w["x0"] for w in group), 2), round(min(w["y0"] for w in group), 2),
                          round(max(w["x1"] for w in group), 2), round(max(w["y1"] for w in group), 2)])
            line_texts.append(" ".join(w["text"] for w in group))
        clause["boxes"] = boxes
        clause["lines"] = line_texts
        clause["quote"] = " ".join(line_texts)   # quote is exactly the highlighted words
        print(clause["clause_id"], "->", len(boxes), "boxes |", " / ".join(line_texts)[:120])
    json.dump(policy, open(policy_path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)


if __name__ == "__main__":
    rebuild(sys.argv[1], sys.argv[2])
