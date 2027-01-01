"""Check every clause quote against the pinned PDF.

    python3 -m tools.verify_clauses

A clause is only usable if its quote really is on the page it cites. The PDF lays
its table out in columns, so the extracted text interleaves the scheme names with
the criteria; the quote is therefore checked as an ordered subsequence of the page
tokens, and footnote digits glued to a word ("household2") are ignored.

Exit code 0 when every clause verifies, 1 when any does not.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PDF = ROOT / "sources" / "nsap-darpg-2025.pdf"


def tokens(text: str) -> list[str]:
    text = unicodedata.normalize("NFKD", text)
    text = re.sub(r"[^a-z0-9 ]+", " ", text.lower())
    return " ".join(text.split()).split()


def _same(word: str, wanted: str) -> bool:
    """Footnote markers are glued to the word they follow: "household2" is "household"."""
    if word == wanted:
        return True
    return word.startswith(wanted) and word[len(wanted):].isdigit()


def ordered_subsequence(needle: list[str], hay: list[str]) -> bool:
    j = 0
    for word in hay:
        if j < len(needle) and _same(word, needle[j]):
            j += 1
    return j == len(needle)


def page_tokens() -> list[list[str]]:
    text = subprocess.run(
        ["pdftotext", "-f", "1", "-l", "20", str(PDF), "-"],
        capture_output=True, text=True, check=True,
    ).stdout
    return [tokens(page) for page in text.split("\f")]


def main() -> int:
    pages = page_tokens()
    failures = 0
    for path in sorted((ROOT / "policies").glob("*.json")):
        policy = json.loads(path.read_text(encoding="utf-8"))
        for clause in policy["clauses"]:
            index = clause["page"] - 1
            ok = index < len(pages) and ordered_subsequence(tokens(clause["quote"]), pages[index])
            failures += 0 if ok else 1
            print(f"{clause['clause_id']:34} page {clause['page']:>2}  verbatim: {ok}")
    print(f"\n{len(list((ROOT / 'policies').glob('*.json')))} policy files checked, {failures} clause(s) failed")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
