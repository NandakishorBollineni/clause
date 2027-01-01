# Clause - build log

Proof of eligibility: a spoken question becomes confirmed facts, reviewed rules decide,
and every condition opens the pinned policy clause behind it.

## What exists (end of night 1, 2 Jan 2027)

| Part | File | State |
| --- | --- | --- |
| Pinned policy + clause evidence | `policies/nsap-nfbs.json`, `sources/nsap-darpg-2025.pdf` | NFBS, India, 3 clauses with page + highlight boxes, draft (no reviewer) |
| Rule engine | `engine/` | typed facts, 6 operators, pass/fail/unknown, exceptions, decision record |
| Intake | `intake/` | Hindi audio -> transcript + candidate facts with quotes, Pydantic-validated |
| Review | `intake/review.py` | editable fields, missing vs unconfirmed, blocking fields |
| App | `app/server.py` | case page, clause page with drawn highlight, remove-fact pause, what-if, Hindi labels via ?lang=hi, /api/case |
| Evaluation | `eval/` | 200 cases (60 routine, 50 threshold, 35 missing, 30 conflict, 25 ambiguous); 200/200, 0 false approvals |
| Tests | `tests/` | 63 passing |

## Run it

    cd /downloads/clause
    python3 -m pytest tests/ -q
    python3 -m uvicorn app.server:app --port 8077      # http://127.0.0.1:8077
    python3 -m engine.cli policies/nsap-nfbs.json cases/eligible.json --allow-draft

`.env` holds GEMINI_API_KEY and GEMINI_MODEL (gitignored, mode 600). The key is also in the
vault as "Gemini API key - hackathon-gemini-newyear (AI Studio)".

## Decisions worth keeping

- The model never decides: it extracts candidate facts only. Python rules decide.
- A missing fact is unknown, never a default. A conflict forces needs_review.
- Quote and highlight are generated from the same word sequence, so they cannot drift.
- `pdftotext -bbox` y-coordinates run from the top of the page, not the bottom.

## Evaluation caveat

The 200 cases are generated from the same rules the engine implements, so a pass proves the
implementation matches the rule table, not that the rule table matches the clauses. Clause
agreement rests on the human review step and on `tests/test_clauses.py`, which re-reads the
PDF and the stored highlight boxes on every run.

## Open

- Policy is v1-draft: a human reviewer must sign the wording before it can decide.
- Three schemes pinned (NFBS, IGNWPS, IGNOAPS) from the same page; all still draft.
- Cross-script duplicate clarification questions (cosmetic).
- Bilingual is partial: fact labels and condition statements switch to Hindi, the banners and
  headings are still English.
- No deployment yet; no video; no README for submission.

## 2 January, 00:55 IST - what is live

The deployed app stores cases in Postgres (Neon, SQL over HTTPS), gives each visitor
their own case behind an opaque cookie, and turns a recorded question into an editable
review before any rule runs. /api/health reports the store backend and whether it answers.
