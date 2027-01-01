# Clause - demo video script (90 seconds)

Voiceover: generated Indian-English narration. The published description must say the
narration is generated. No camera. Screen capture of the live app at
https://clause-virid.vercel.app.

Target length 90 seconds. The working app is on screen from the first second.

---

## 0:00 - 0:08 | Open on the answer

Screen: the case page with the Hindi question and the green "Likely eligible" banner.

Narration:
"A widow in India asks in Hindi what help she can get. This is the answer, and more
importantly, this is the proof of the answer."

## 0:08 - 0:26 | The proof, and the pause

Screen: scroll the conditions table, then click "Remove this fact" on the bread-winner's age.

Narration:
"Every condition on this page comes from a government clause. Watch what happens when I
remove one fact. The case pauses. It does not guess the age, and it does not fill the gap
to give a nicer answer. That refusal is the product."

## 0:26 - 0:44 | The clause behind the condition

Screen: click through to the clause page; show the quote, the source URL, the sha256, and
the page image with the highlighted row.

Narration:
"Each condition opens the clause it came from: the exact words, the page, the sha256 of the
pinned document, and the page itself with the relevant row highlighted. Anyone can check it
in ten seconds."

## 0:44 - 1:06 | A recorded question becomes confirmed facts

Screen: the ask page; choose the Hindi recording; show the review with the transcript, the
proposed facts and the quotes; tick two facts; submit; the case updates.

Narration:
"Now the intake. The applicant records a question in Hindi. Gemini transcribes it and
proposes only the facts it actually heard, each one carrying the words that support it.
Nothing is used until the applicant confirms it. The model never decides anything."

## 1:06 - 1:22 | Under the hood

Screen: the repo README, the policy JSON, the test run.

Narration:
"Under the hood: three schemes, a typed policy file per scheme, six operators, and ninety-nine
tests including a two-hundred-case evaluation suite. Cases live in Postgres, so a reload does
not lose anyone's work."

## 1:22 - 1:30 | Close

Screen: back to the case page, then the two links.

Narration:
"Clause shows its work, and it stops when it does not know. It is a preliminary check, not a
grant. The link is below."

---

## Notes for the edit

- No music under the narration; the content is the point.
- Captions on, generated from this script, so the video is readable without sound.
- The demo must show the working app within the first 20 seconds, which it does at 0:00.
- Keep it under 120 seconds; judges only watch the first two minutes.
- Description text: "Narration is generated. Live app: https://clause-virid.vercel.app.
  Code: https://github.com/NandakishorBollineni/clause. Built with the Gemini API
  (gemini-3.5-flash-lite) for runtime transcription and fact extraction."
