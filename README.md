# Clause — proof of eligibility

A benefits navigator that turns a spoken question into a preliminary eligibility check.
Every result opens the rule it came from and the words that decided it.

Built for **Build the future with the Gemini API** (Google DeepMind × Cerebral Valley), 2027.

## The problem

People in India miss benefits they qualify for because the rules are dense, scattered and
written for administrators. The failure is not a lack of information; it is that nobody can
tell you which sentence decides your case.

## What it does

1. **Intake.** A spoken question in Hindi or Hinglish is transcribed by Gemini and turned into
   candidate facts, each carrying the exact words that support it. Nothing is confirmed for the
   applicant: every value is shown with its quote and confidence, and can be corrected.
2. **Rules.** A deterministic Python engine evaluates confirmed facts against a pinned,
   versioned policy. It never executes model-written code. Each condition returns pass, fail or
   unknown, and a missing fact is unknown — never a default.
3. **Evidence.** Selecting a condition opens the pinned PDF at the stored page with the stored
   highlight drawn on the sentence, plus the document's URL, SHA-256 and retrieval time.
4. **Refusal.** Remove a fact and the case pauses with the question it needs, instead of guessing.

The model's job is to understand the applicant. The decision belongs to reviewed rules, and the
proof belongs to the applicant.

## Layout

    engine/       deterministic rules: facts, operators, policy loading, decisions
    intake/       Gemini audio intake, schema validation, editable review
    app/          FastAPI demo UI: case page, clause page with highlight, remove-a-fact pause
    policies/     pinned policy records (scheme, version, clauses, conditions)
    sources/      the pinned government PDFs
    tests/        43 tests: boundaries, missing facts, conflicts, clause integrity, app routes
    tools/        clause extraction and highlight rebuilding from the PDF

## Run

    pip install -r requirements.txt
    python3 -m pytest tests/ -q
    python3 -m uvicorn app.server:app --port 8077

`GEMINI_API_KEY` and `GEMINI_MODEL` come from the environment (see `.env.example`).

## Status

Demo on one scheme (NSAP National Family Benefit Scheme, India) with the rule text in draft
pending reviewer sign-off. Two more schemes, document intake, the 200-case evaluation suite,
bilingual report and what-if mode are in progress.

## Limits

- Only the administering agency can grant a benefit. This is a preliminary check.
- BPL status is a list-based fact; the app can record it, not compute it.
- The demo runs on the draft policy and says so on every page.
