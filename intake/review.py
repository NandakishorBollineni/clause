"""Candidate facts become an editable review, and only a confirmed review becomes a FactSet.

Nothing here decides anything. A missing required fact stays missing, and the review
carries the question that would resolve it.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from engine.model import Evidence, FactSet, FactState

from .schema import ExtractionResult

FIELD_LABELS = {
    "breadwinner_deceased": ("Has the family's bread-winner died?", "क्या परिवार के कमाने वाले की मृत्यु हो गई है?"),
    "breadwinner_age_at_death": ("How old was the bread-winner at death?", "मृत्यु के समय कमाने वाले की उम्र कितनी थी?"),
    "applicant_is_widow": ("Is the applicant widowed?", "क्या आवेदक विधवा हैं?"),
    "applicant_is_surviving_head": ("Is the applicant the surviving head of the household?", "क्या आवेदक परिवार के जीवित मुखिया हैं?"),
    "bpl_status": ("Is the family on the Below Poverty Line list?", "क्या परिवार बीपीएल सूची में है?"),
    "children_count": ("How many children are in the household?", "परिवार में कितने बच्चे हैं?"),
    "state_or_region": ("Which state do you live in?", "आप किस राज्य में रहते हैं?"),
    "applicant_age": ("How old is the applicant?", "आवेदक की उम्र कितनी है?"),
}


@dataclass
class ReviewField:
    field: str
    label_en: str
    label_hi: str
    value: Any = None
    confidence: float | None = None
    spoken_quote: str | None = None
    required: bool = False
    confirmed: bool = False
    editable: bool = True

    def confirm(self, value: Any | None = None) -> "ReviewField":
        if value is not None:
            self.value = value
        self.confirmed = True
        return self


@dataclass
class Review:
    extraction: ExtractionResult
    fields: list[ReviewField] = field(default_factory=list)
    questions: list[str] = field(default_factory=list)

    def get(self, name: str) -> ReviewField:
        for f in self.fields:
            if f.field == name:
                return f
        raise KeyError(name)

    def edit(self, name: str, value: Any) -> ReviewField:
        f = self.get(name)
        f.value = value
        f.confirmed = True
        return f

    def confirm_all_extracted(self) -> "Review":
        for f in self.fields:
            if f.value is not None:
                f.confirmed = True
        return self

    def missing_required(self) -> list[ReviewField]:
        """Required facts the recording never stated: these need a question."""
        return [f for f in self.fields if f.required and f.value is None]

    def unconfirmed_required(self) -> list[ReviewField]:
        """Required facts that have a value but no applicant confirmation yet."""
        return [f for f in self.fields if f.required and f.value is not None and not f.confirmed]

    def blocking_fields(self) -> list[ReviewField]:
        """Everything that must be settled before the rules may run."""
        return [f for f in self.fields if f.required and (f.value is None or not f.confirmed)]

    def to_factset(self) -> FactSet:
        fs = FactSet()
        for f in self.fields:
            if f.value is None or not f.confirmed:
                continue
            evidence = Evidence(kind="audio", ref="intake", quote=f.spoken_quote or "confirmed by applicant")
            fs.set(f.field, f.value, evidence)
        return fs

    def summary(self) -> dict[str, Any]:
        return {
            "transcript": self.extraction.transcript_original,
            "translation": self.extraction.transcript_english,
            "fields": [
                {"field": f.field, "label_en": f.label_en, "value": f.value,
                 "confidence": f.confidence, "quote": f.spoken_quote,
                 "required": f.required, "confirmed": f.confirmed}
                for f in self.fields
            ],
            "questions": self.questions,
            "missing": [f.field for f in self.missing_required()],
            "unconfirmed": [f.field for f in self.unconfirmed_required()],
            "blocked_on": [f.field for f in self.blocking_fields()],
        }


def build_review(extraction: ExtractionResult, required_fields: list[str],
                 optional_fields: list[str] | None = None) -> Review:
    review = Review(extraction=extraction)
    extracted = extraction.fact_map()
    order = list(dict.fromkeys([*required_fields, *(optional_fields or []), *extracted.keys()]))
    for name in order:
        label_en, label_hi = FIELD_LABELS.get(name, (name, name))
        fact = extracted.get(name)
        review.fields.append(ReviewField(
            field=name, label_en=label_en, label_hi=label_hi,
            value=fact.value if fact else None,
            confidence=fact.confidence if fact else None,
            spoken_quote=fact.spoken_quote if fact else None,
            required=name in required_fields,
            confirmed=False,
        ))
    review.questions = _dedupe(extraction.needs_clarification)
    for f in reversed(review.missing_required()):
        if not any(_same_question(f.label_en, q) for q in review.questions):
            review.questions.insert(0, f.label_en)
    return review


def _norm(text: str) -> str:
    return " ".join(ch for ch in text.lower() if ch.isalnum() or ch.isspace()).split() and \
        " ".join(" ".join(ch for ch in text.lower() if ch.isalnum() or ch.isspace()).split())


def _same_question(a: str, b: str) -> bool:
    ta, tb = set(_norm(a).split()), set(_norm(b).split())
    if not ta or not tb:
        return False
    return len(ta & tb) / len(ta | tb) > 0.6


def _dedupe(questions: list[str]) -> list[str]:
    out: list[str] = []
    for q in questions:
        if not any(_same_question(q, kept) for kept in out):
            out.append(q)
    return out
