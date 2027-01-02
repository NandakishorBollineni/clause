"""Clause - a local demo of the eligibility desk.

Two routes matter for tonight: the case page, which shows the decision and its
conditions, and the clause page, which shows the pinned PDF page with the stored
highlight drawn on it. Removing a fact re-evaluates and pauses the case.
"""
from __future__ import annotations

import io
import json
import re
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from PIL import Image, ImageDraw

from engine import FactSet, evaluate, load_policy
from intake.gemini import ExtractionError, extract_from_audio, extract_from_document
from intake.review import build_review
from engine.model import Evidence, FactState
from engine.policy import PolicyError
from store import StoreError, new_case_id, open_store

ROOT = Path(__file__).resolve().parents[1]
PDF = ROOT / "sources" / "nsap-darpg-2025.pdf"
POLICY_DIR = ROOT / "policies"
POLICY_PATH = POLICY_DIR / "nsap-nfbs.json"

app = FastAPI(title="Clause")


@app.middleware("http")
async def strip_serverless_prefix(request: Request, call_next):
    """Vercel forwards every path to /api/index, so the original path arrives prefixed.

    Locally nothing matches the prefix and this is a no-op.
    """
    prefix = "/api/index"
    path = request.scope.get("path", "/")
    if path == prefix or path.startswith(prefix + "/"):
        request.scope["path"] = path[len(prefix):] or "/"
    return await call_next(request)


@app.middleware("http")
async def attach_session(request: Request, call_next):
    """Give every visitor an opaque case id in a cookie. The facts live in the store."""
    existing = request.cookies.get(COOKIE, "")
    fresh = SESSION_RE.match(existing) is None
    case_id = new_case_id() if fresh else existing
    request.state.case_id = case_id
    response = await call_next(request)
    if fresh:
        response.set_cookie(
            COOKIE, case_id, max_age=60 * 60 * 24 * 30,
            httponly=True, samesite="lax", secure=request.url.scheme == "https",
        )
    return response
POLICIES = {load_policy(str(path)).scheme_id: load_policy(str(path))
            for path in sorted(POLICY_DIR.glob("*.json"))}
policy = POLICIES["nsap-nfbs"]
DEFAULT_SCHEME = "nsap-nfbs"


def scheme_policy(name: str | None):
    """The policy for a scheme name, falling back to NFBS rather than failing."""
    return POLICIES.get(name or DEFAULT_SCHEME, POLICIES[DEFAULT_SCHEME])


def find_clause(clause_id: str):
    """A clause may belong to any encoded scheme; the source document is shared."""
    for candidate in POLICIES.values():
        try:
            return candidate, candidate.clause(clause_id)
        except PolicyError:
            continue
    raise PolicyError(f"no clause {clause_id} in any encoded scheme")

QUESTION_HI = "मेरे पति की मृत्यु हो गई है। मेरे दो बच्चे हैं। मुझे कौन सी सहायता मिल सकती है?"
QUESTION_EN = "My husband has passed away. I have two children. What help can I get?"

FIELD_LABELS_HI = {
    "breadwinner_deceased": "परिवार के कमाने वाले की मृत्यु हुई है",
    "breadwinner_age_at_death": "मृत्यु के समय कमाने वाले की उम्र",
    "bpl_status": "परिवार बीपीएल सूची में है",
    "applicant_is_surviving_head": "आवेदक परिवार के जीवित मुखिया हैं",
    "applicant_is_widow": "आवेदक विधवा हैं",
    "children_count": "परिवार में बच्चे",
}

FIELD_LABELS = {
    "breadwinner_deceased": "The family's bread-winner has died",
    "breadwinner_age_at_death": "Bread-winner's age at death",
    "bpl_status": "Household is on the Below Poverty Line list",
    "applicant_is_surviving_head": "Applicant is the surviving head of the household",
    "applicant_is_widow": "Applicant is widowed",
    "children_count": "Children in the household",
}

SEED = {
    "breadwinner_deceased": True,
    "breadwinner_age_at_death": 45,
    "bpl_status": True,
    "applicant_is_surviving_head": True,
    "applicant_is_widow": True,
    "children_count": 2,
}

COOKIE = "clause_session"
SESSION_RE = re.compile(r"^[A-Za-z0-9_-]{20,64}$")


class LazyStore:
    """Built on first use, never at import: a store fault may cost a case, not the app."""

    def __init__(self) -> None:
        self._store = None

    def _get(self):
        if self._store is None:
            try:
                self._store = open_store()
            except Exception as exc:  # noqa: BLE001 - any construction fault degrades
                raise StoreError(str(exc)) from exc
        return self._store

    def __getattr__(self, name):
        return getattr(self._get(), name)


STORE = LazyStore()


def seeded() -> FactSet:
    """The demo case: one recorded question, already confirmed into facts."""
    fs = FactSet()
    for name, value in SEED.items():
        fs.set(name, value, Evidence(kind="user", ref="demo question", quote=QUESTION_EN))
    return fs


FALLBACK: dict[str, FactSet] = {}


def facts_for(request: Request) -> FactSet:
    """The visitor's own case. It starts empty: nothing is assumed about anybody."""
    case_id = request.state.case_id
    try:
        facts = STORE.load(case_id)
        if facts is None:
            facts = FactSet()
            persist(case_id, facts)
            note(case_id, "case_created")
        return facts
    except StoreError:
        # A store problem must not turn the desk into an error page. Keep answering
        # from this instance's memory; /api/health is where the problem shows.
        return FALLBACK.setdefault(case_id, FactSet())


def persist(case_id: str, facts: FactSet) -> None:
    FALLBACK[case_id] = facts
    try:
        STORE.save(case_id, facts)
    except StoreError:
        pass


def note(case_id: str, kind: str, detail: dict | None = None) -> None:
    try:
        STORE.log(case_id, kind, detail)
    except StoreError:
        pass


def decision_for(fs: FactSet, active_policy=None):
    return evaluate(active_policy or policy, fs, require_approved=False)  # demo runs on the draft policy


UI = {
    "en": {
        "asked": "What she asked", "facts": "Confirmed facts", "conditions": "Conditions, from the pinned rule",
        "condition": "Condition", "outcome": "Outcome", "evidence": "Evidence", "value": "Value", "state": "State",
        "fact": "Fact", "remove": "Remove this fact", "reset": "Reset case", "whatif": "What if", "try": "Try it",
        "eligible": "Likely eligible", "ineligible": "Likely ineligible", "paused": "Paused, nothing decided",
        "open_clause": "open clause", "language": "हिंदी",
        "ask_h": "Ask about a scheme",
        "ask_intro": ("Record the question in Hindi or English and Clause will transcribe it, propose "
                      "the facts it hears, and ask you to confirm each one before any rule runs. "
                      "Nothing is decided from a recording on its own."),
        "ask_label": "Your recording (wav or mp3, under 4 MB, up to a minute)",
        "ask_button": "Transcribe and review the facts",
        "ask_note": ("The recording is sent to Google's Gemini API to be transcribed, and is not kept "
                     "after the request. If the service is unavailable, the case can still be filled "
                     "in by hand from the case page."),
        "back_case": "← back to the case",
        "said_h": "What was said",
        "nothing_yet": "Nothing is decided yet",
        "nothing_yet_body": ("Confirm only the facts you know to be true. Anything left unticked is "
                             "not used by the rules."),
        "proposed": "Proposed facts",
        "use_it": "Use it",
        "confirm": "confirm",
        "needed_by_rules": " · needed by the rules",
        "questions_h": "Questions a caseworker would ask next",
        "none": "None.",
        "apply_btn": "Use the confirmed facts",
        "clause_h": "Clause",
        "source_page": "Page {page} of the pinned document",
        "page_highlight": "The page, with the stored highlight",
        "quote_note": "The source document is in English; the quote is shown exactly as printed.",
        "ask_record": "Record a question",
        "load_example": "load the worked example",
        "start_h": "Start with a recording, or with the worked example",
        "start_body": "Nothing has been stated about anyone yet, so the rules have nothing to run on.",
        "example_note": "(a widow with two children, as recorded in Hindi).",
        "ask_link": "Ask with a recording instead of typing",
        "upload_link": "Fill the facts from a document photo",
        "waiting": "waiting for your confirmation",
        "needed": "needed but not stated",
        "decisive": "decisive conditions",
        "nothing_assumed": "Nothing is assumed in the meantime.",
        "rules_cannot": "The rules cannot run to a result yet.",
        "yes": "yes", "no": "no", "not_stated": "not stated",
        "waiting_value": "waiting for your confirmation",
        "state_confirmed": "confirmed", "state_candidate": "candidate",
        "state_missing": "missing", "state_conflict": "conflict",
        "try_placeholder": "value",
        "header_sub": "Proof of eligibility · NFBS · India · demo on a draft policy",
        "pdf_h": "The pinned document, opened at the cited page",
        "pdf_note": ("Page {page} of the PDF the rule was read from, in your browser's own viewer, "
                     "so you can scroll, zoom and check the surrounding table."),
        "pdf_open": "Open page {page} of the PDF in a new tab",
        "highlight_note": ("The same page with the stored highlight drawn on it, exactly as the rule "
                           "engine holds it."),
        "pdf_fallback": ("This browser has no built-in PDF viewer, so page {page} is shown as an "
                         "image of the PDF page. Open the PDF below to read it in your own reader."),
    },
    "hi": {
        "asked": "उन्होंने क्या पूछा", "facts": "पुष्ट तथ्य", "conditions": "शर्तें, तय नियम से",
        "condition": "शर्त", "outcome": "परिणाम", "evidence": "प्रमाण", "value": "मान", "state": "स्थिति",
        "fact": "तथ्य", "remove": "यह तथ्य हटाएँ", "reset": "फिर से शुरू करें", "whatif": "क्या हो अगर", "try": "देखें",
        "eligible": "संभवतः पात्र", "ineligible": "संभवतः अपात्र", "paused": "रुका हुआ, कुछ तय नहीं",
        "open_clause": "धारा खोलें", "language": "English",
        "ask_h": "योजना के बारे में पूछें",
        "ask_intro": ("प्रश्न हिंदी या अंग्रेज़ी में रिकॉर्ड करें। क्लॉज़ उसे लिखकर, जो तथ्य सुनता है उन्हें "
                      "सुझाएगा, और कोई भी नियम चलने से पहले हर तथ्य की पुष्टि आपसे माँगेगा। "
                      "सिर्फ़ रिकॉर्डिंग से कुछ तय नहीं होता।"),
        "ask_label": "आपकी रिकॉर्डिंग (wav या mp3, 4 MB से कम, एक मिनट तक)",
        "ask_button": "लिखकर तथ्य दिखाएँ",
        "ask_note": ("रिकॉर्डिंग सिर्फ़ लिखने के लिए Google के Gemini API को भेजी जाती है और अनुरोध के बाद "
                     "नहीं रखी जाती। सेवा उपलब्ध न हो तो मामला हाथ से भी भरा जा सकता है।"),
        "back_case": "← मामले पर वापस",
        "said_h": "उन्होंने क्या कहा",
        "nothing_yet": "अभी कुछ तय नहीं हुआ",
        "nothing_yet_body": ("सिर्फ़ वही तथ्य पुष्टि करें जो आप जानते हैं सही हैं। बिना पुष्टि वाला तथ्य "
                             "नियमों में नहीं जाता।"),
        "proposed": "सुझाए गए तथ्य",
        "use_it": "इस्तेमाल करें",
        "confirm": "पुष्टि करें",
        "needed_by_rules": " · नियम के लिए ज़रूरी",
        "questions_h": "आगे क्या पूछा जाएगा",
        "none": "कोई नहीं।",
        "apply_btn": "पुष्टि किए तथ्य इस्तेमाल करें",
        "clause_h": "धारा",
        "source_page": "तय दस्तावेज़ का पृष्ठ {page}",
        "page_highlight": "पृष्ठ, चिह्नित भाग के साथ",
        "quote_note": "स्रोत दस्तावेज़ अंग्रेज़ी में है; उद्धरण वैसा ही दिखाया गया है जैसा छपा है।",
        "ask_record": "प्रश्न रिकॉर्ड करें",
        "load_example": "उदाहरण देखें",
        "start_h": "रिकॉर्डिंग से शुरू करें, या उदाहरण देखें",
        "start_body": "किसी के बारे में अभी कुछ नहीं कहा गया, इसलिए नियमों के पास चलाने को कुछ नहीं है।",
        "example_note": "(एक विधवा, दो बच्चे, जैसा हिंदी में रिकॉर्ड किया गया)।",
        "ask_link": "टाइप करने के बजाय रिकॉर्डिंग से पूछें",
        "upload_link": "दस्तावेज़ की फ़ोटो से तथ्य भरें",
        "waiting": "आपकी पुष्टि की प्रतीक्षा",
        "needed": "ज़रूरी, पर कहा नहीं गया",
        "decisive": "निर्णायक शर्तें",
        "nothing_assumed": "इस बीच कुछ भी मान नहीं लिया गया।",
        "rules_cannot": "नियम अभी किसी नतीजे तक नहीं पहुँच सकते।",
        "yes": "हाँ", "no": "नहीं", "not_stated": "नहीं बताया गया",
        "waiting_value": "आपकी पुष्टि की प्रतीक्षा",
        "state_confirmed": "पुष्ट", "state_candidate": "प्रस्तावित",
        "state_missing": "अनुपलब्ध", "state_conflict": "अंतर",
        "try_placeholder": "मान",
        "header_sub": "पात्रता का प्रमाण · एनएफबीएस · भारत · ड्राफ़्ट नीति पर डेमो",
        "pdf_h": "तय दस्तावेज़, उद्धृत पृष्ठ पर खुला हुआ",
        "pdf_note": ("जिस पृष्ठ से नियम पढ़ा गया, वही पृष्ठ आपके ब्राउज़र के अपने व्यूअर में, "
                     "ताकि आप आसपास की तालिका भी देख सकें।"),
        "pdf_open": "पृष्ठ {page} की पीडीएफ़ नए टैब में खोलें",
        "highlight_note": "यही पृष्ठ, संग्रहित चिह्न के साथ, जैसा नियम इंजन रखता है।",
        "pdf_fallback": ("इस ब्राउज़र में पीडीएफ़ व्यूअर नहीं है, इसलिए पृष्ठ {page} पीडीएफ़ पृष्ठ की "
                         "तस्वीर के रूप में दिखाया गया है। पीडीएफ़ नीचे खोलकर अपने रीडर में पढ़ें।"),
    },
}

CSS = """
:root { --ink:#141414; --muted:#6b6b6b; --line:#e3e1da; --paper:#fbfaf7; --green:#14532d;
        --amber:#9a3412; --pass:#166534; --fail:#b91c1c; }
* { box-sizing: border-box; }
body { margin:0; background:var(--paper); color:var(--ink);
       font-family: -apple-system, "Segoe UI", Inter, Helvetica, Arial, sans-serif; }
header { background:var(--green); color:#fff; padding:18px 28px; }
header h1 { margin:0; font-size:22px; letter-spacing:.2px; }
header p { margin:4px 0 0; font-size:13px; color:#cfe8d9; }
main { max-width:1040px; margin:0 auto; padding:28px; }
.card { background:#fff; border:1px solid var(--line); border-radius:10px; padding:20px 22px; margin-bottom:18px; }
h2 { font-size:13px; text-transform:uppercase; letter-spacing:.08em; color:var(--muted); margin:0 0 12px; }
.said .hi { font-size:20px; line-height:1.5; }
.said .en { color:var(--muted); font-size:14px; margin-top:6px; }
table { width:100%; border-collapse:collapse; }
td, th { text-align:left; padding:9px 8px; border-bottom:1px solid var(--line); font-size:14px; vertical-align:top; }
th { color:var(--muted); font-weight:600; font-size:12px; text-transform:uppercase; letter-spacing:.06em; }
.banner { border-radius:10px; padding:16px 20px; margin-bottom:18px; font-size:15px; }
.banner.ok { background:#ecfdf3; border:1px solid #b7e4c7; }
.banner.pause { background:#fff7ed; border:1px solid #fed7aa; }
.banner.stop { background:#fef2f2; border:1px solid #fecaca; }
.banner strong { display:block; font-size:18px; margin-bottom:4px; }
.pill { display:inline-block; font-size:11px; padding:2px 8px; border-radius:999px; border:1px solid var(--line); color:var(--muted); }
.outcome { font-weight:700; font-size:12px; text-transform:uppercase; letter-spacing:.06em; }
.outcome.pass { color:var(--pass); } .outcome.fail { color:var(--fail); } .outcome.unknown { color:var(--amber); }
button { font:inherit; font-size:13px; border:1px solid var(--line); background:#fff; border-radius:7px;
         padding:5px 10px; cursor:pointer; }
button:hover { border-color:#bbb; }
a { color:var(--green); }
.quote { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size:13px; background:#f6f5f1;
         border-left:3px solid var(--green); padding:10px 12px; margin:12px 0; }
.meta { color:var(--muted); font-size:12px; }
.pageimg { width:100%; border:1px solid var(--line); border-radius:6px; }
.schemes { display:flex; flex-wrap:wrap; gap:8px; margin-bottom:18px; }
.tab { font-size:13px; padding:7px 12px; border:1px solid var(--line); border-radius:999px; background:#fff; color:var(--ink); text-decoration:none; }
.tab.on { background:var(--green); border-color:var(--green); color:#fff; }
.pdfview { width:100%; height:70vh; min-height:420px; border:1px solid var(--line); border-radius:6px; background:#f6f5f1; }
.footer { color:var(--muted); font-size:12px; margin-top:22px; }
.skip { position:absolute; left:-9999px; }
.skip:focus { left:8px; top:8px; z-index:10; background:#fff; padding:8px 12px; border-radius:6px; }
:focus-visible { outline:3px solid #14532d; outline-offset:2px; }
button[aria-busy="true"] { opacity:.6; cursor:progress; }
.msg { border-radius:8px; padding:10px 14px; font-size:14px; margin:0 0 14px; }
.msg.bad { background:#fef2f2; border:1px solid #fecaca; }
.table-wrap { overflow-x:auto; }
@media (max-width: 640px) {
  header { padding:14px 16px; }
  header h1 { font-size:19px; }
  main { padding:16px; }
  .card { padding:16px; }
  table, thead, tbody, tr, td, th { display:block; }
  thead { display:none; }
  tr { border-bottom:1px solid var(--line); padding:10px 0; }
  tr:last-child { border-bottom:none; }
  td { border:none; padding:2px 0; }
  .said .hi { font-size:17px; }
  .banner strong { font-size:16px; }
}
"""


PDF_JS = """
(function () {
  var has = false;
  try {
    has = !!(navigator.mimeTypes && navigator.mimeTypes['application/pdf']) ||
          (navigator.plugins && Array.prototype.some.call(navigator.plugins, function (p) {
             return /pdf/i.test(p.name);
          }));
  } catch (e) { has = false; }
  var frame = document.getElementById("pdfview");
  var fallback = document.getElementById("pdffallback");
  if (has && frame) {
    frame.hidden = false;
    if (fallback) fallback.hidden = true;
  }
})();
"""

BUSY_JS = """
document.addEventListener("submit", function (event) {
  var form = event.target;
  var buttons = form.querySelectorAll("button[type=submit]");
  buttons.forEach(function (button) {
    button.setAttribute("aria-busy", "true");
    button.dataset.label = button.textContent;
    button.textContent = "Working…";
    button.disabled = true;
  });
  form.setAttribute("aria-busy", "true");
});
"""


def page(title: str, body: str, lang: str = "en", status_code: int = 200) -> HTMLResponse:
    return HTMLResponse(f"""<!doctype html><html lang="{lang}"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title} · Clause</title><style>{CSS}</style></head><body>
<a class="skip" href="#main">Skip to the content</a>
<header><h1>Clause</h1><p>{UI.get(lang, UI['en'])['header_sub']}</p></header>
<main id="main">{body}</main>
<script>{BUSY_JS}</script><script>{PDF_JS}</script></body></html>""", status_code=status_code)



@app.get("/", response_class=HTMLResponse)
def index(request: Request, lang: str = "en", scheme: str = DEFAULT_SCHEME) -> HTMLResponse:
    fs = facts_for(request)
    active = scheme_policy(scheme)
    decision = decision_for(fs, active)
    hi = lang == "hi"
    t = UI["hi"] if hi else UI["en"]
    labels = FIELD_LABELS_HI if hi else FIELD_LABELS
    rows = []
    state_labels = {"confirmed": t["state_confirmed"], "candidate": t["state_candidate"],
                    "missing": t["state_missing"], "conflict": t["state_conflict"]}
    for name, label in labels.items():
        fact = fs.get(name)
        value = fact.value if fact.state is FactState.CONFIRMED else None
        if fact.state is FactState.CANDIDATE:
            shown = t["waiting_value"]
        elif value is None:
            shown = t["not_stated"]
        else:
            shown = t["yes"] if value is True else t["no"] if value is False else str(value)
        action = ("<form method='post' action='/facts/%s/remove' style='margin:0'>"
                  "<button type='submit'>%s</button></form>" % (name, t["remove"]))
        rows.append(f"<tr><td>{label}</td><td><strong>{shown}</strong></td>"
                    f"<td><span class='pill'>{state_labels.get(fact.state.value, fact.state.value)}</span></td><td>{action}</td></tr>")

    cond_rows = []
    for c in decision.conditions:
        clause = active.clause(c.clause_id)
        text = c.statement
        if hi:
            text = next((x.statement_hi for x in active.conditions if x.condition_id == c.condition_id), None) or c.statement
        cond_rows.append(
            f"<tr><td>{text}</td>"
            f"<td><span class='outcome {c.outcome.value}'>{c.outcome.value}</span></td>"
            f"<td><a href='/clause/{c.clause_id}?scheme={active.scheme_id}{'&lang=hi' if hi else ''}'>{t['open_clause']} · p.{clause.page}</a></td></tr>")

    if decision.verdict.value == "likely_eligible":
        banner = (f"<div class='banner ok' role='status'><strong>{t['eligible']}</strong>"
                  f"All required conditions pass on the confirmed facts. Benefit: one-time "
                  f"Rs {active.benefit.get('amount_inr', 0):,}. This is a preliminary check; only "
                  f"the administering agency can grant it.</div>")
    elif decision.verdict.value == "likely_ineligible":
        banner = (f"<div class='banner stop' role='status'><strong>{t['ineligible']}</strong>"
                  f"Decisive condition: {', '.join(decision.decisive_conditions)}. "
                  f"Reason codes: {', '.join(decision.reason_codes)}.</div>")
    else:
        names = FIELD_LABELS_HI if hi else FIELD_LABELS
        parts = []
        if decision.unconfirmed_fields:
            parts.append(t["waiting"] + ": " + ", ".join(names.get(f, f) for f in decision.unconfirmed_fields))
        if decision.missing_fields:
            parts.append(t["needed"] + ": " + ", ".join(names.get(f, f) for f in decision.missing_fields))
        if not parts:
            parts.append(t["decisive"] + ": " + ", ".join(decision.decisive_conditions))
        banner = (f"<div class='banner pause' role='status'><strong>{t['paused']}</strong>"
                  + t["rules_cannot"] + " " + "; ".join(parts) + ". " + t["nothing_assumed"] + "</div>")

    empty = not any(fs.get(name).state is FactState.CONFIRMED for name in FIELD_LABELS)
    ask_href = "/ask?lang=hi" if hi else "/ask"
    start = "" if not empty else f"""
    <div class="card"><h2>{t['start_h']}</h2>
      <p>{t['start_body']}</p>
      <p><a href="{ask_href}"><strong>{t['ask_record']}</strong></a>
         <form method="post" action="/example" style="display:inline"><button type="submit">{t['load_example']}</button></form>
         {t['example_note']}</p>
    </div>"""

    tabs = " ".join(
        f"<a class='tab{' on' if key == active.scheme_id else ''}' href='/?scheme={key}{'&lang=hi' if hi else ''}'>{POLICIES[key].scheme_name}</a>"
        for key in sorted(POLICIES))
    body = f"""
    <nav class="schemes" aria-label="Schemes">{tabs}</nav>
    {start}
    <div class="card said"><h2>{t['asked']}</h2>
      <div class="hi">{QUESTION_HI}</div><div class="en">“{QUESTION_EN}”</div></div>
    {banner}
    <div class="card"><h2>{t['facts']}</h2>
      <div class="table-wrap"><table><thead><tr><th scope="col">{t['fact']}</th><th scope="col">{t['value']}</th><th scope="col">{t['state']}</th><th scope="col"><span class="visually-hidden"></span></th></tr></thead><tbody>{''.join(rows)}</tbody></table></div>
      <form method="post" action="/reset" style="margin-top:14px"><button type="submit">{t['reset']}</button></form>
      <p class="meta" style="margin-top:12px"><a href="{ask_href}">{t['ask_link']}</a> ·
         <a href="/upload{'?lang=hi' if hi else ''}">{t['upload_link']}</a></p>
      <form method="post" action="/what-if" style="margin-top:12px; display:flex; gap:8px; align-items:center">
        <input type="hidden" name="scheme" value="{active.scheme_id}">
        <span class="meta">{t['whatif']}</span>
        <select name="field">{''.join(f"<option value='{n}'>{l}</option>" for n, l in labels.items())}</select>
        <input name="value" placeholder="{t['try_placeholder']}" style="width:90px; padding:5px 8px; border:1px solid var(--line); border-radius:7px">
        <button type="submit">{t['try']}</button>
      </form>
    </div>
    <div class="card"><h2>{t['conditions']}</h2>
      <div class="table-wrap"><table><thead><tr><th scope="col">{t['condition']}</th><th scope="col">{t['outcome']}</th><th scope="col">{t['evidence']}</th></tr></thead><tbody>{''.join(cond_rows)}</tbody></table></div>
    </div>
    <p class="meta"><a href="{'/' if hi else '/?lang=hi'}">{t['language']}</a></p>
    <p class="footer">Rule version {decision.rule_version} · source sha256 {policy.source['sha256'][:16]}… ·
      every condition links to the clause it comes from.</p>"""
    return page("Case", body, lang="hi" if hi else "en")


def parse_value(raw: str):
    low = raw.strip().lower()
    if low in {"yes", "true", "1"}:
        return True
    if low in {"no", "false", "0"}:
        return False
    try:
        return int(raw)
    except ValueError:
        return raw.strip()


@app.post("/what-if", response_class=HTMLResponse)
def what_if(request: Request, field: str = Form(...), value: str = Form(...),
            scheme: str = Form(DEFAULT_SCHEME)) -> HTMLResponse:
    """Evaluate a copy with one edited fact and show exactly which condition moved."""
    t = UI["en"]
    active = scheme_policy(scheme)
    original_fs = facts_for(request)
    original = decision_for(original_fs, active)
    if field not in FIELD_LABELS:
        return page("What-if", f"""<div class="msg bad">There is no fact called
          <strong>{field}</strong> in this case.</div><p><a href="/">← back to the case</a></p>""",
                    status_code=400)
    trial_fs = original_fs.copy()
    trial_fs.override(field, parse_value(value))
    try:
        trial = decision_for(trial_fs, active)
    except Exception:
        return page("What-if", f"""<div class="msg bad">The rules could not be run with
          <strong>{FIELD_LABELS[field]}</strong> set to <strong>{value}</strong>. Try a
          number or yes/no.</div><p><a href="/">← back to the case</a></p>""", status_code=400)

    before = {c.condition_id: c for c in original.conditions}
    rows = []
    for c in trial.conditions:
        prev = before[c.condition_id]
        if prev.outcome.value != c.outcome.value:
            clause = active.clause(c.clause_id)
            rows.append(
                f"<tr><td>{c.statement}</td>"
                f"<td><span class='outcome {prev.outcome.value}'>{prev.outcome.value}</span>"
                f" → <span class='outcome {c.outcome.value}'>{c.outcome.value}</span></td>"
                f"<td><a href='/clause/{c.clause_id}'>{t['open_clause']} · p.{clause.page}</a></td></tr>")
    changed = "".join(rows) or "<tr><td colspan='3'>No condition changed.</td></tr>"
    body = f"""
    <div class="card"><h2>What-if</h2>
      <p>Changed <strong>{FIELD_LABELS.get(field, field)}</strong> to <strong>{value}</strong> in a copy.
         The original case is untouched.</p>
      <table>
        <tr><th></th><th>Verdict</th></tr>
        <tr><td>Original</td><td><span class="outcome">{original.verdict.value}</span></td></tr>
        <tr><td>With this change</td><td><span class="outcome">{trial.verdict.value}</span></td></tr>
      </table>
    </div>
    <div class="card"><h2>What moved</h2>
      <table><tr><th>Condition</th><th>Outcome</th><th>Evidence</th></tr>{changed}</table>
    </div>
    <p><a href="/">← back to the case</a></p>"""
    return page("What-if", body)


@app.post("/example")
def load_example(request: Request) -> RedirectResponse:
    """Load the worked example: one recorded Hindi question, already confirmed."""
    persist(request.state.case_id, seeded())
    note(request.state.case_id, "example_loaded")
    return RedirectResponse("/", status_code=303)


@app.post("/facts/{field}/remove")
def remove_fact(request: Request, field: str) -> RedirectResponse:
    fs = facts_for(request)
    fs.unset(field)
    persist(request.state.case_id, fs)
    note(request.state.case_id, "fact_removed", {"field": field})
    return RedirectResponse("/", status_code=303)


@app.post("/reset")
def reset(request: Request) -> RedirectResponse:
    case_id = request.state.case_id
    try:
        STORE.drop(case_id)
    except StoreError:
        pass
    persist(case_id, FactSet())
    note(case_id, "reset")
    return RedirectResponse("/", status_code=303)


@app.get("/source.pdf")
def source_pdf() -> Response:
    """The pinned document, served as a PDF so a browser opens it at a page anchor."""
    if not PDF.exists():  # pragma: no cover - the file ships with the repo
        return Response("the pinned document is missing", status_code=404, media_type="text/plain")
    return Response(
        PDF.read_bytes(), media_type="application/pdf",
        headers={
            "Content-Disposition": 'inline; filename="nsap-darpg-2025.pdf"',
            "Cache-Control": "public, max-age=3600",
            "Accept-Ranges": "bytes",
        },
    )


@app.get("/clause/{clause_id}.png")
def clause_image(clause_id: str) -> Response:
    _, clause = find_clause(clause_id)
    # The page is pre-rendered at build time so the deployed app needs no poppler.
    prerendered = ROOT / "app" / "static" / "pages" / f"page-{clause.page}.png"
    if prerendered.exists():
        img = Image.open(prerendered).convert("RGB")
    else:
        import subprocess, tempfile, os
        fd, tmp = tempfile.mkstemp(suffix="")
        os.close(fd)
        os.unlink(tmp)
        try:
            subprocess.run(["pdftoppm", "-f", str(clause.page), "-l", str(clause.page), "-r", "130",
                            "-png", "-singlefile", str(PDF), tmp], check=True, capture_output=True)
            img = Image.open(tmp + ".png").convert("RGB")
        finally:
            for path in (tmp, tmp + ".png"):
                if os.path.exists(path):
                    os.unlink(path)
    draw = ImageDraw.Draw(img)
    scale = 130 / 72.0
    for x0, y0, x1, y1 in clause.boxes:
        draw.rectangle([x0 * scale, y0 * scale, x1 * scale, y1 * scale], outline=(180, 30, 30), width=3)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return Response(buf.getvalue(), media_type="image/png")




@app.get("/clause/{clause_id}", response_class=HTMLResponse)
def clause_page(clause_id: str, lang: str = "en") -> HTMLResponse:
    try:
        active, clause = find_clause(clause_id)
    except PolicyError:
        return page("No such clause", f"""<div class="msg bad">There is no clause
          <strong>{clause_id}</strong> in the pinned document. Every condition on the case
          page links to one that exists.</div><p><a href="/">← back to the case</a></p>""",
                    status_code=404)
    src = policy.source
    hi = lang == "hi"
    t = UI["hi"] if hi else UI["en"]
    statement = ""
    if hi:
        for condition in policy.conditions:
            if condition.clause_id == clause.clause_id:
                statement = f"<p>{condition.statement_hi}</p>"
                break
    body = f"""
    <div class="card"><h2>{t['clause_h']} {clause.clause_id}</h2>
      {statement}
      <div class="quote" lang="en">{clause.quote}</div>
      <p class="meta">{t['quote_note']}</p>
      <p class="meta">{active.scheme_name} · {t['source_page'].format(page=clause.page)} · {src['title']} · {src['publisher']}</p>
      <p class="meta">Source: <a href="{src['url']}">{src['url']}</a><br>
         sha256 {src['sha256']}<br>retrieved {src['retrieved_at']}</p>
      <p><a href="/{'?lang=hi' if hi else ''}">{t['back_case']}</a></p>
    </div>
    <div class="card"><h2>{t['pdf_h']}</h2>
      <p class="meta">{t['pdf_note'].format(page=clause.page)}</p>
      <iframe class="pdfview" id="pdfview" src="/source.pdf#page={clause.page}&view=FitH"
              title="{t['pdf_h']} - page {clause.page}" loading="lazy" hidden></iframe>
      <img class="pageimg" id="pdffallback" src="/clause/{clause.clause_id}.png"
           alt="page {clause.page} of the pinned document">
      <p class="meta">{t['pdf_fallback'].format(page=clause.page)}</p>
      <p class="meta"><a href="/source.pdf#page={clause.page}&view=FitH" target="_blank" rel="noopener">{t['pdf_open'].format(page=clause.page)}</a></p>
    </div>
    <div class="card"><h2>{t['page_highlight']}</h2>
      <p class="meta">{t['highlight_note']}</p>
      <img class="pageimg" src="/clause/{clause.clause_id}.png" alt="page {clause.page} with highlight">
    </div>"""
    return page("Clause", body, lang=lang)


@app.exception_handler(Exception)
async def unhandled(request: Request, exc: Exception) -> HTMLResponse:
    return page("Something broke", """
    <div class="msg bad"><strong>This page could not be drawn.</strong></div>
    <div class="card"><p>Nothing about the case was changed. Reload to try again; if it
      keeps happening, the fault is here rather than in the rules.</p></div>""",
                status_code=500)


MAX_UPLOAD = 4 * 1024 * 1024


def required_fields() -> list[str]:
    return sorted({name for condition in policy.conditions for name in condition.fields})


def ask_page(message: str = "", bad: bool = False, lang: str = "en") -> HTMLResponse:
    t = UI["hi"] if lang == "hi" else UI["en"]
    note = f"<div class='msg bad'>{message}</div>" if message and bad else (
        f"<div class='msg'>{message}</div>" if message else "")
    body = f"""
    {note}
    <div class="card"><h2>{t['ask_h']}</h2>
      <p>{t['ask_intro']}</p>
      <form method="post" action="/ask" enctype="multipart/form-data">
        <input type="hidden" name="lang" value="{lang}">
        <p><label for="audio"><strong>{t['ask_label']}</strong></label><br>
        <input id="audio" name="audio" type="file" accept="audio/*" required></p>
        <p><button type="submit">{t['ask_button']}</button></p>
      </form>
      <p class="meta">{t['ask_note']}</p>
    </div>
    <p><a href="/{'?lang=hi' if lang == 'hi' else ''}">{t['back_case']}</a></p>"""
    return page("Ask", body, lang=lang)


@app.get("/ask", response_class=HTMLResponse)
def ask_form(lang: str = "en") -> HTMLResponse:
    return ask_page(lang="hi" if lang == "hi" else "en")


@app.post("/ask", response_class=HTMLResponse)
async def ask(request: Request, audio: UploadFile = File(...), lang: str = Form("en")) -> HTMLResponse:
    """One recording in, a review of candidate facts out. Never a decision."""
    lang = "hi" if lang == "hi" else "en"
    t = UI["hi"] if lang == "hi" else UI["en"]
    data = await audio.read()
    if not data:
        return ask_page("That file was empty, so there was nothing to transcribe." if lang == "en"
                        else "फ़ाइल खाली थी, इसलिए लिखने को कुछ नहीं था।", bad=True, lang=lang)
    if len(data) > MAX_UPLOAD:
        return ask_page("That recording is over the 4 MB limit this deployment accepts. "
                        "Trim it to under a minute and try again." if lang == "en" else
                        "रिकॉर्डिंग 4 MB की सीमा से बड़ी है। एक मिनट से छोटी करके फिर कोशिश करें।",
                        bad=True, lang=lang)
    suffix = Path(audio.filename or "question.wav").suffix.lower()
    if suffix not in {".wav", ".mp3", ".mpeg", ".m4a", ".ogg"}:
        return ask_page("Clause takes wav, mp3, m4a or ogg audio." if lang == "en"
                        else "क्लॉज़ wav, mp3, m4a या ogg ऑडियो लेता है।", bad=True, lang=lang)

    import tempfile
    tmp = Path(tempfile.mkstemp(suffix=suffix)[1])
    try:
        tmp.write_bytes(data)
        extraction = extract_from_audio(tmp, required_fields=required_fields())
    except ExtractionError as exc:
        # A missing key or an exhausted quota must never look like a decision.
        reason = str(exc)
        if lang == "hi":
            message = ("लिखने की सेवा इस डिप्लॉयमेंट पर सेट नहीं है, इसलिए रिकॉर्डिंग पढ़ी नहीं जा सकी। "
                       "मामला हाथ से भरा जा सकता है।" if "GEMINI_API_KEY" in reason else
                       "लिखने की सेवा ने अभी जवाब नहीं दिया, इसलिए रिकॉर्डिंग पढ़ी नहीं जा सकी। कुछ नहीं "
                       "बदला। एक मिनट बाद फिर कोशिश करें, या तथ्य हाथ से भरें।")
        elif "GEMINI_API_KEY" in reason:
            message = ("The transcription service is not configured on this deployment, so the "
                       "recording could not be read. The case can still be filled in by hand.")
        else:
            message = ("The transcription service did not answer just now, so the recording "
                       "could not be read. Nothing was changed. Try again in a minute, or fill "
                       "the facts in by hand.")
        return ask_page(message, bad=True, lang=lang)
    finally:
        tmp.unlink(missing_ok=True)

    return render_review(extraction, lang)


def render_review(extraction, lang: str) -> HTMLResponse:
    """The one review screen. Every box arrives unticked, whatever the source was."""
    t = UI["hi"] if lang == "hi" else UI["en"]
    review = build_review(extraction, required_fields())
    rows = []
    for f in review.fields:
        if f.value is None and not f.required:
            continue
        value = "" if f.value is None else ("yes" if f.value is True else "no" if f.value is False else str(f.value))
        quote = f"<div class='meta'>“{f.spoken_quote}”</div>" if f.spoken_quote else ""
        required = t["needed_by_rules"] if f.required else ""
        label = f.label_hi if lang == "hi" else f.label_en
        rows.append(f"""<tr><td><label for="f_{f.field}">{label}</label>{required}{quote}</td>
          <td><input id="f_{f.field}" name="value_{f.field}" value="{value}" style="width:110px;padding:5px 8px;border:1px solid var(--line);border-radius:7px"></td>
          <td><label><input type="checkbox" name="confirm_{f.field}"> {t['confirm']}</label></td></tr>""")

    questions = "".join(f"<li>{q}</li>" for q in review.questions) or f"<li>{t['none']}</li>"
    body = f"""
    <div class="card said"><h2>{t['said_h']}</h2>
      <div class="hi">{extraction.transcript_original}</div>
      <div class="en">“{extraction.transcript_english}”</div>
      <p class="meta">{extraction.detected_language} · {extraction.model}</p>
    </div>
    <div class="banner pause" role="status"><strong>{t['nothing_yet']}</strong>
      {t['nothing_yet_body']}</div>
    <form method="post" action="/facts/apply">
      <input type="hidden" name="lang" value="{lang}">
      <div class="card"><h2>{t['proposed']}</h2>
        <div class="table-wrap"><table><thead><tr><th scope="col">{t['fact']}</th><th scope="col">{t['value']}</th><th scope="col">{t['use_it']}</th></tr></thead>
        <tbody>{''.join(rows)}</tbody></table></div>
      </div>
      <div class="card"><h2>{t['questions_h']}</h2><ol>{questions}</ol></div>
      <p><button type="submit">{t['apply_btn']}</button></p>
    </form>
    <p><a href="/{'?lang=hi' if lang == 'hi' else ''}">{t['back_case']}</a></p>"""
    return page("Review", body, lang=lang)


DOC_TYPES = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
             ".webp": "image/webp", ".heic": "image/heic", ".pdf": "application/pdf"}


def upload_page(message: str = "", bad: bool = False, lang: str = "en") -> HTMLResponse:
    t = UI["hi"] if lang == "hi" else UI["en"]
    note = f"<div class='msg bad'>{message}</div>" if message and bad else (
        f"<div class='msg'>{message}</div>" if message else "")
    back = "/?lang=hi" if lang == "hi" else "/"
    if lang == "hi":
        heading = "दस्तावेज़ की फ़ोटो से तथ्य भरें"
        intro = ("राशन कार्ड, बीपीएल कार्ड, मृत्यु प्रमाण पत्र या बैंक पासबुक की साफ़ फ़ोटो अपलोड करें। "
                 "क्लॉज़ सिर्फ़ वही पढ़ेगा जो दस्तावेज़ पर छपा है, हर तथ्य के साथ छपे शब्द दिखाएगा, और "
                 "कोई भी नियम चलने से पहले हर तथ्य की पुष्टि आपसे माँगेगा।")
        label = "दस्तावेज़ की फ़ोटो (jpg, png, webp, heic या pdf, 4 MB से कम)"
        button = "दस्तावेज़ पढ़कर तथ्य दिखाएँ"
        note_text = ("फ़ोटो सिर्फ़ पढ़ने के लिए Google के Gemini API को भेजी जाती है और अनुरोध के बाद "
                     "नहीं रखी जाती। दस्तावेज़ सिर्फ़ वही साबित करता है जो उस पर छपा है।")
        link = "रिकॉर्डिंग से पूछें"
        title = "दस्तावेज़"
    else:
        heading = "Fill the facts from a photo of a document"
        intro = ("Upload a clear photo of a ration card, BPL card, death certificate or bank passbook. "
                 "Clause reads only what the document prints, shows the printed words behind each fact, "
                 "and asks you to confirm every fact before any rule runs.")
        label = "Photo of the document (jpg, png, webp, heic or pdf, under 4 MB)"
        button = "Read the document and review the facts"
        note_text = ("The photo is sent to Google's Gemini API to be read, and is not kept after the "
                     "request. A document proves only what it prints.")
        link = "Ask with a recording instead"
        title = "Document"
    body = f"""
    {note}
    <div class="card"><h2>{heading}</h2>
      <p>{intro}</p>
      <form method="post" action="/upload" enctype="multipart/form-data">
        <input type="hidden" name="lang" value="{lang}">
        <p><label for="document"><strong>{label}</strong></label><br>
        <input id="document" name="document" type="file" accept="image/*,application/pdf" required></p>
        <p><button type="submit">{button}</button></p>
      </form>
      <p class="meta">{note_text}</p>
      <p><a href="/ask{'?lang=hi' if lang == 'hi' else ''}">{link}</a></p>
    </div>
    <p><a href="{back}">{t['back_case']}</a></p>"""
    return page(title, body, lang=lang)


@app.get("/upload", response_class=HTMLResponse)
def upload_form(lang: str = "en") -> HTMLResponse:
    return upload_page(lang="hi" if lang == "hi" else "en")


@app.post("/upload", response_class=HTMLResponse)
async def upload(request: Request, document: UploadFile = File(...),
                 lang: str = Form("en")) -> HTMLResponse:
    """A photo in, the same unticked review out. Never a decision."""
    lang = "hi" if lang == "hi" else "en"
    data = await document.read()
    if not data:
        return upload_page("That file was empty, so there was nothing to read." if lang == "en"
                           else "फ़ाइल खाली थी, इसलिए पढ़ने को कुछ नहीं था।", bad=True, lang=lang)
    if len(data) > MAX_UPLOAD:
        return upload_page("That file is over the 4 MB limit this deployment accepts." if lang == "en"
                           else "फ़ाइल 4 MB की सीमा से बड़ी है।", bad=True, lang=lang)
    suffix = Path(document.filename or "document.jpg").suffix.lower()
    if suffix not in DOC_TYPES:
        return upload_page("Clause takes a jpg, png, webp, heic or pdf document." if lang == "en"
                           else "क्लॉज़ jpg, png, webp, heic या pdf लेता है।", bad=True, lang=lang)

    import tempfile
    tmp = Path(tempfile.mkstemp(suffix=suffix)[1])
    try:
        tmp.write_bytes(data)
        extraction = extract_from_document(tmp, required_fields=required_fields())
    except ExtractionError as exc:
        reason = str(exc)
        if lang == "hi":
            message = ("पढ़ने की सेवा इस डिप्लॉयमेंट पर सेट नहीं है, इसलिए दस्तावेज़ पढ़ा नहीं जा सका। "
                       "मामला हाथ से भरा जा सकता है।" if "GEMINI_API_KEY" in reason else
                       "पढ़ने की सेवा ने अभी जवाब नहीं दिया, इसलिए दस्तावेज़ पढ़ा नहीं जा सका। कुछ नहीं बदला।")
        elif "GEMINI_API_KEY" in reason:
            message = ("The document reader is not configured on this deployment, so the file could "
                       "not be read. The case can still be filled in by hand.")
        else:
            message = ("The document reader did not answer just now, so the file could not be read. "
                       "Nothing was changed. Try again in a minute, or fill the facts in by hand.")
        return upload_page(message, bad=True, lang=lang)
    finally:
        tmp.unlink(missing_ok=True)

    return render_review(extraction, lang)


@app.post("/facts/apply")
async def apply_facts(request: Request) -> RedirectResponse:
    form = await request.form()
    facts = facts_for(request)
    applied, left_unconfirmed = [], []
    for key, value in form.items():
        if not key.startswith("value_"):
            continue
        name = key[6:]
        if name not in FIELD_LABELS:
            continue
        raw = str(value).strip()
        if not raw:
            continue
        if form.get("confirm_" + name):
            facts.override(name, parse_value(raw))
            applied.append(name)
        elif facts.get(name).state is not FactState.CONFIRMED:
            # Proposed by the model, not confirmed by the applicant: kept as a candidate
            # so the case can say it is waiting, and never used by the rules. A value the
            # applicant already confirmed is not quietly replaced by a model guess.
            facts.propose(name, parse_value(raw), Evidence(kind="model", ref="recording",
                                                          quote="proposed by transcription"))
            left_unconfirmed.append(name)
    persist(request.state.case_id, facts)
    note(request.state.case_id, "facts_from_recording",
         {"confirmed": applied, "waiting_for_confirmation": left_unconfirmed})
    lang = str(form.get("lang") or "en")
    return RedirectResponse("/?lang=hi" if lang == "hi" else "/", status_code=303)


@app.get("/api/health")
def api_health() -> dict:
    version = policy.version if isinstance(policy.version, dict) else {}
    try:
        healthy = STORE.healthy()
    except StoreError:
        healthy = False
    problem = None if healthy else STORE.probe()
    return {"store": STORE.backend(), "store_healthy": healthy, "store_problem": problem,
            "rule_version": version.get("label"), "policy_status": version.get("status")}


@app.get("/api/case")
def api_case(request: Request) -> dict:
    decision = decision_for(facts_for(request))
    return {"verdict": decision.verdict.value, "conditions": [
        {"id": c.condition_id, "outcome": c.outcome.value, "clause": c.clause_id}
        for c in decision.conditions], "missing": decision.missing_fields}
