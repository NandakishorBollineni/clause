# Gemini New Year Hackathon - submission pack (draft, not submitted)

Held until he approves. Nothing here has been entered into the form, Devpost or Cerebral Valley.

Read 2 January 2027, 00:58 IST, from the event page
https://cerebralvalley.ai/e/gemini-new-year-hackathon and the submission guide
https://cdn.cerebralvalley.ai/build-the-future-with-the-gemini-api-submission-guide-dcf9934f7db8d284.pdf

Deadline used: 10 January 2027, 11:59pm Pacific = 11 January 2027, 1:29pm IST (event page).
The submission guide PDF still says 4 January; the event page is newer and is what the
Official Rules sit on.

---

## 1. Project title and pitch (required; pitch 160 characters maximum)

**Title:** Clause: Proof of Eligibility

**Pitch (147 characters):**
A widow asks in Hindi. Clause shows which welfare conditions she meets, each linked to
the clause and page it came from, and pauses when a fact is missing.

## 2. Project description (required)

Clause answers one question well: can this household get this benefit, and why.

A person records a short question in Hindi. Clause transcribes it with the Gemini API and
proposes the facts it actually heard, each one carrying the words that support it. Nothing
is used until the applicant confirms it. The rules engine then runs a typed policy - six
operators over a National Social Assistance Programme policy pinned to the DRAPG District
Manual of November 2025 - and returns one of three verdicts: likely eligible, likely
ineligible, or paused. Paused is a real answer: if a fact is missing or unconfirmed, the
app says so and refuses to guess.

Every condition on the case page links to the exact clause it came from, and the clause
page shows the stored quote, the source URL, the sha256 of the PDF and the page image with
the highlighted text. Removing a fact re-evaluates the case live, which is the whole
argument in one click: the proof tree moves, and it stops rather than filling the gap.

Who it helps: applicants and frontline caseworkers dealing with schemes whose eligibility
text is a PDF table. It is a preliminary check, not a grant; the app says that on every
result. The three schemes covered are NFBS (Rs 20,000 on the death of a bread-winner),
IGNWPS (widow pension) and IGNOAPS (old-age pension).

Under the hood: a FastAPI app on Vercel, cases stored in Postgres (Neon) behind an opaque
session cookie, an append-only event log per case, 102 tests including a 200-case evaluation
suite, and no API key in the browser.

The limit, stated plainly: the policy is encoded and machine-checked, but it is not yet
signed off by a caseworker, so the app labels every page "demo on a draft policy" and runs
the rules with the approval gate off. The sign-off step exists in the product because a
system that decides about a person's benefits should not be the thing that certifies its own
reading of the law. What is verified: tools/verify_clauses.py checks every clause quote
against the text of the pinned PDF page, in order, and reports five of five clauses verbatim
across the three policies.

## 3. Live working app URL (required)

https://clause-virid.vercel.app

## 4. Code link (required: public repo with README, or AI Studio link)

https://github.com/NandakishorBollineni/clause

README covers setup, the policy format, how to run the tests and how the Gemini path is
configured. Licence notice: viewable for judging only, all other rights reserved. The
submission guide states entrants keep 100% ownership, so this is compatible.

### Limits and verification, in one line for the form if there is a field for it

Encoded and machine-checked, not yet caseworker-approved: every clause quote is verified
verbatim against the pinned DRAPG page by tools/verify_clauses.py (5 of 5 clauses, 2 January
2027), and the app says "draft policy" on every page until a human signs.

## 5. Public demo video link (required, 60-120s, English, YouTube/Vimeo/Loom)

FILE READY, NOT YET HOSTED. /downloads/clause-demo-v3.mp4, 87 seconds, 1920x1080, h264 with
audio throughout, 4.5 MB, generated Indian-English narration (disclosed in the description).
Every app frame is a capture of the production site taken 2 January 2027 at 01:07 IST.
Working app on screen at second 0. The cut includes the refusal scene: a recorded question proposes facts, none is ticked, and the case stops and names the fact it is waiting for. Hosting needs his YouTube, Vimeo or Loom account.

Description to paste with it: "Clause: Proof of Eligibility. A widow asks in Hindi; Clause
shows which welfare conditions she meets, each linked to the clause and page it came from,
and pauses when a fact is missing. Narration is generated. Live app:
https://clause-virid.vercel.app. Code: https://github.com/NandakishorBollineni/clause. Built
with the Gemini API (gemini-3.5-flash-lite) for runtime transcription and fact extraction.
The policy is encoded and machine-checked, not yet signed off by a caseworker, and the app
says so on every page."

## 6. Gemini API write-up (required, 150-300 words)

Clause calls the Gemini API at runtime, once per submitted recording, in the intake step.

The request sends the audio inline (base64, wav or mp3) with a system instruction that
constrains the model to three jobs: transcribe verbatim in the spoken script, translate
faithfully, and extract only facts the speaker actually states. The response is forced
through a JSON schema (responseSchema) with temperature 0, so the model returns typed
fields, a confidence score and - for every value - the exact spoken words that support it.
Values arrive as strings and are coerced and range-checked server-side, then validated by
Pydantic: a fact with no spoken quote fails validation and is dropped. The model is
gemini-3.5-flash-lite, configurable by environment variable.

Everything the model returns is a candidate. The applicant confirms each fact on a review
page, and only confirmed facts reach the rules engine. The model never decides anything and
never sees the policy.

Failures are handled, not hidden: 429 and 5xx retry with exponential backoff, and if the
key is missing or the quota is exhausted the page says so and invites the applicant to fill
the facts in by hand. The key lives only in the server environment; no key is in the client
bundle or the repository.

Disclosures: FastAPI, Pydantic, Pillow, Uvicorn, psycopg-free Postgres access over Neon's
SQL-over-HTTP endpoint, Vercel hosting, Neon database. No starter template, no third-party
API beyond Gemini, no local Gemma. The source PDF is the DRAPG District Manual (November
2025), pinned by URL and sha256 in the policy file.

## 7. Team and focus area (required)

Solo: Bollineni Nanda Kishor, India (kishorboll2004@gmail.com).
Focus area, if asked: social impact / civic technology.

## 8. Public social post URL (optional)

Not prepared. If he wants the spotlight route, the post needs his words and his account.

## 9. Models and tools (if the form asks)

gemini-3.5-flash-lite via the Gemini API (generateContent with responseSchema).
Python 3.12, FastAPI, Pydantic 2, Pillow, Vercel, Neon Postgres.

---

## Pre-submission checklist from the guide, against this entry

1. Incognito check of app, repo and video - app and repo done, video file ready, hosting pending.
2. Video 60-120s, English, working app within 20s - done: 87s, app on screen at 0:00, refusal scene included.
3. App calls Gemini at runtime on a current model - yes, gemini-3.5-flash-lite, verified
   live on 2 January at 00:56 IST with a real Hindi recording.
4. No hardcoded keys in repo or bundle - .env and .git-token are gitignored; the key is set
   only in the Vercel environment.
5. App online through 8 January (11 January if judging extends) - yes, Vercel production.
6. Publish early - waiting on his approval by his instruction.
7. Write-up explains the integration and disclosures - section 6.
8. Team listed accurately and eligible - solo, age 22, India, not a Google or Cerebral
   Valley employee, not a judge, not a government employee.
