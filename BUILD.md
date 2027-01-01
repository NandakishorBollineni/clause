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
| App | `app/server.py` | case page, clause page with drawn highlight, remove-fact pause, /api/case |
| Tests | `tests/` | 43 passing |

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

## Open

- Policy is v1-draft: a human reviewer must sign the wording before it can decide.
- One scheme only; the plan asks for three in one jurisdiction.
- Cross-script duplicate clarification questions (cosmetic).
- No deployment yet; no video; no README for submission.
