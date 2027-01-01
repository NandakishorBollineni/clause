"""The evidence links must still point at the words they claim.

Every test here re-reads the pinned PDF rather than trusting the stored record.
"""
import hashlib
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

from extract_clause import page_words  # noqa: E402
from engine import load_policy  # noqa: E402

PDF = ROOT / "sources" / "nsap-darpg-2025.pdf"


def norm(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()


@pytest.fixture(scope="module")
def policy():
    return load_policy(str(ROOT / "policies" / "nsap-nfbs.json"))


def test_pinned_pdf_hash_matches_record(policy):
    digest = hashlib.sha256(PDF.read_bytes()).hexdigest()
    assert digest == policy.source["sha256"]


@pytest.mark.parametrize("clause_id", ["nfbs.c1.loss_and_age",
                                       "nfbs.c2.breadwinner_definition",
                                       "nfbs.c3.payee"])
def test_boxes_contain_exactly_the_quoted_words(policy, clause_id):
    clause = policy.clause(clause_id)
    words = page_words(str(PDF), clause.page)
    inside = []
    for box in clause.boxes:
        x0, y0, x1, y1 = box
        picked = [w for w in words
                  if x0 - 1 <= (w["x0"] + w["x1"]) / 2 <= x1 + 1
                  and y0 - 1 <= (w["y0"] + w["y1"]) / 2 <= y1 + 1]
        picked.sort(key=lambda w: (round(w["y0"], 1), w["x0"]))
        inside.append(" ".join(w["text"] for w in picked))
    assert norm(" ".join(inside)) == norm(clause.quote)


def test_every_condition_cites_a_clause_with_a_page(policy):
    for cond in policy.conditions:
        clause = policy.clause(cond.clause_id)
        assert clause.page >= 1
        assert len(clause.quote) > 20
        assert clause.boxes, f"{clause.clause_id} has no highlight boxes"


def test_quote_is_not_invented_for_the_wrong_page(policy):
    clause = policy.clause("nfbs.c1.loss_and_age")
    other_page_text = norm(" ".join(w["text"] for w in page_words(str(PDF), 7)))
    assert norm(clause.quote) not in other_page_text
