"""Audio in, structured candidate facts out.

The model is only allowed to return the shape defined in intake/schema.py, and only
values it can point at in the recording. Everything it returns is a candidate: nothing
here confirms a fact or decides anything.
"""
from __future__ import annotations

import base64
import json
import os
import random
import time
import urllib.error
import urllib.request
from pathlib import Path

from pydantic import ValidationError

from .schema import ExtractionResult

API_ROOT = "https://generativelanguage.googleapis.com/v1beta"
DEFAULT_MODEL = "gemini-3.5-flash-lite"

SYSTEM_PROMPT = """You are the intake step of a benefits-eligibility assistant used in India.

You will hear one short spoken question, usually in Hindi or Hinglish. Do three things:

1. Transcribe it verbatim in the script it was spoken (Devanagari for Hindi), and give a
   faithful English translation.
2. Extract only facts the speaker actually states, using the allowed fields.
   - Use null when the speaker does not state it. Never infer a value from context,
     from what is typical, or from another field.
   - A widow saying her husband died means breadwinner_deceased = true. It does NOT
     mean you know his age, the household's BPL status, or who the head of household is.
   - bpl_status may only be set when the speaker says they have a BPL card, ration card
     of that kind, or that the family is below the poverty line.
   - For every value, spoken_quote must be the exact words from the recording that
     support it. If you cannot quote it, do not return the field.
3. List in needs_clarification the questions a caseworker would have to ask next,
   phrased for the applicant, in the order that most changes the outcome.

Confidence is your own 0 to 1 estimate that the value is both heard correctly and
means what you think. Be conservative: 0.9 or above only when the words are
unambiguous. Do not add commentary outside the JSON."""

RESPONSE_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "transcript_original": {"type": "STRING"},
        "transcript_english": {"type": "STRING"},
        "detected_language": {"type": "STRING"},
        "facts": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "field": {"type": "STRING", "enum": [
                        "breadwinner_deceased", "breadwinner_age_at_death", "applicant_is_widow",
                        "applicant_is_surviving_head", "bpl_status", "children_count",
                        "state_or_region"]},
                    "value": {"type": "STRING", "nullable": True,
                              "description": "true/false, a whole number as text, or a place name; null when not stated"},
                    "confidence": {"type": "NUMBER"},
                    "spoken_quote": {"type": "STRING"},
                    "note": {"type": "STRING", "nullable": True},
                },
                "required": ["field", "confidence", "spoken_quote"],
            },
        },
        "needs_clarification": {"type": "ARRAY", "items": {"type": "STRING"}},
    },
    "required": ["transcript_original", "transcript_english", "detected_language", "facts",
                 "needs_clarification"],
}

BOOL_FIELDS = {"breadwinner_deceased", "applicant_is_widow", "applicant_is_surviving_head", "bpl_status"}
INT_FIELDS = {"breadwinner_age_at_death", "children_count"}


class ExtractionError(RuntimeError):
    pass


def _env(name: str) -> str | None:
    value = os.environ.get(name)
    if value:
        return value
    env = Path(__file__).resolve().parents[1] / ".env"
    if env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            if line.startswith(f"{name}="):
                return line.split("=", 1)[1].strip()
    return None


def _api_key() -> str:
    key = _env("GEMINI_API_KEY")
    if not key:
        raise ExtractionError("GEMINI_API_KEY is not set")
    return key


def _coerce(raw: dict) -> dict:
    """The schema carries values as strings so the model cannot smuggle a wrong type."""
    for fact in raw.get("facts", []):
        name, value = fact.get("field"), fact.get("value")
        if value is None:
            continue
        if name in BOOL_FIELDS:
            if isinstance(value, str):
                low = value.strip().lower()
                if low in {"true", "yes", "haan", "haan ji"}:
                    fact["value"] = True
                elif low in {"false", "no", "nahi", "nahin"}:
                    fact["value"] = False
                else:
                    fact["value"] = None
        elif name in INT_FIELDS:
            try:
                fact["value"] = int(str(value).strip())
            except (TypeError, ValueError):
                fact["value"] = None
    return raw


def extract_from_audio(path: str | Path, model: str | None = None, timeout: int = 60,
                       attempts: int = 3, required_fields: list[str] | None = None) -> ExtractionResult:
    audio = Path(path)
    if not audio.exists():
        raise ExtractionError(f"audio file not found: {audio}")
    mime = "audio/mpeg" if audio.suffix.lower() in {".mp3", ".mpeg"} else "audio/wav"
    prompt = SYSTEM_PROMPT
    if required_fields:
        prompt += ("\n\nThe rules for the scheme this applicant is asking about need these facts: "
                   + ", ".join(required_fields)
                   + ". Ask for the ones the recording does not state, most decisive first, "
                     "and do not invent them.")
    payload = {
        "system_instruction": {"parts": [{"text": prompt}]},
        "contents": [{"role": "user", "parts": [
            {"text": "Transcribe this recording and extract the facts it states."},
            {"inline_data": {"mime_type": mime, "data": base64.b64encode(audio.read_bytes()).decode()}},
        ]}],
        "generationConfig": {
            "temperature": 0,
            "responseMimeType": "application/json",
            "responseSchema": RESPONSE_SCHEMA,
        },
    }
    return _generate(payload, model, timeout, attempts)


def _generate(payload: dict, model: str | None = None, timeout: int = 60,
              attempts: int = 3) -> ExtractionResult:
    """Send one request and turn the answer into a validated ExtractionResult."""
    model = model or _env("GEMINI_MODEL") or DEFAULT_MODEL
    url = f"{API_ROOT}/models/{model}:generateContent"
    body = json.dumps(payload).encode()

    last_error = None
    for attempt in range(attempts):
        request = urllib.request.Request(url, data=body, method="POST", headers={
            "x-goog-api-key": _api_key(), "content-type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                data = json.loads(response.read().decode())
            break
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode()[:400]
            last_error = f"HTTP {exc.code}: {detail}"
            if exc.code in {429, 500, 503} and attempt < attempts - 1:
                time.sleep((2 ** attempt) + random.random())
                continue
            raise ExtractionError(last_error) from exc
        except urllib.error.URLError as exc:
            last_error = f"network error: {exc}"
            if attempt < attempts - 1:
                time.sleep((2 ** attempt) + random.random())
                continue
            raise ExtractionError(last_error) from exc
    else:
        raise ExtractionError(last_error or "extraction failed")

    try:
        text = data["candidates"][0]["content"]["parts"][0]["text"]
    except (KeyError, IndexError) as exc:
        raise ExtractionError(f"unexpected response shape: {json.dumps(data)[:300]}") from exc

    try:
        parsed = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ExtractionError(f"model did not return JSON: {text[:300]}") from exc

    parsed = _coerce(parsed)
    try:
        result = ExtractionResult.model_validate(parsed)
    except ValidationError as exc:
        raise ExtractionError(f"model output failed validation: {exc}") from exc
    result.model = model
    return result


DOCUMENT_PROMPT = """You are the intake step of a benefits-eligibility assistant used in India.

You will see one photograph of a document an applicant has: a ration card, a BPL card, a
death certificate, a bank passbook page or a pension order.

1. Transcribe the printed text you can actually read. If part of it is unreadable, say so in
   the transcript rather than guessing.
2. Extract only facts the document itself states, using the allowed fields.
   - Use null when the document does not state it. Never infer a value from the type of
     document, from what such documents usually say, or from another field.
   - For every value, spoken_quote must be the exact printed words that support it. If you
     cannot quote them, do not return the field.
3. List in needs_clarification the questions a caseworker would have to ask next.

A document proves only what it prints. A name on a ration card does not prove who the head of
the household is, and a death certificate does not prove the household is on the BPL list.
Do not add commentary outside the JSON."""


def extract_from_document(path: str | Path, model: str | None = None, timeout: int = 60,
                          attempts: int = 3, required_fields: list[str] | None = None) -> ExtractionResult:
    """A photo of a document in, the same candidate facts out."""
    doc = Path(path)
    if not doc.exists():
        raise ExtractionError(f"document file not found: {doc}")
    suffix = doc.suffix.lower()
    mime = {".pdf": "application/pdf", ".png": "image/png", ".webp": "image/webp",
            ".heic": "image/heic"}.get(suffix, "image/jpeg")
    prompt = DOCUMENT_PROMPT
    if required_fields:
        prompt += ("\n\nThe rules for the scheme this applicant is asking about need these facts: "
                   + ", ".join(required_fields)
                   + ". Ask for the ones the document does not state, most decisive first, "
                     "and do not invent them.")
    payload = {
        "system_instruction": {"parts": [{"text": prompt}]},
        "contents": [{"role": "user", "parts": [
            {"text": "Read this document and extract the facts it states."},
            {"inline_data": {"mime_type": mime, "data": base64.b64encode(doc.read_bytes()).decode()}},
        ]}],
        "generationConfig": {
            "temperature": 0,
            "responseMimeType": "application/json",
            "responseSchema": RESPONSE_SCHEMA,
        },
    }
    return _generate(payload, model, timeout, attempts)