"""The only shape a model extraction is allowed to take.

Every value is nullable on purpose: the model must be able to say "not stated"
rather than fill a gap. A fact with no spoken support is rejected at validation.
"""
from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator

FIELDS = [
    "breadwinner_deceased",
    "breadwinner_age_at_death",
    "applicant_is_widow",
    "applicant_is_surviving_head",
    "bpl_status",
    "children_count",
    "state_or_region",
    "applicant_age",
]


class ExtractedFact(BaseModel):
    field: Literal[
        "breadwinner_deceased", "breadwinner_age_at_death", "applicant_is_widow",
        "applicant_is_surviving_head", "bpl_status", "children_count", "state_or_region",
        "applicant_age",
    ]
    value: Optional[bool | int | str] = None
    confidence: float = Field(ge=0.0, le=1.0)
    spoken_quote: str = Field(min_length=1, description="The exact words from the audio that support this value")
    note: Optional[str] = None

    @field_validator("value")
    @classmethod
    def _type_matches_field(cls, value, info):
        name = info.data.get("field")
        if value is None:
            return value
        if name in {"breadwinner_deceased", "applicant_is_widow", "applicant_is_surviving_head", "bpl_status"}:
            if not isinstance(value, bool):
                raise ValueError(f"{name} must be true or false")
        elif name in {"breadwinner_age_at_death", "children_count", "applicant_age"}:
            if isinstance(value, bool) or not isinstance(value, int):
                raise ValueError(f"{name} must be a whole number")
            if not 0 <= value <= 120:
                raise ValueError(f"{name} out of plausible range")
        elif name == "state_or_region" and not isinstance(value, str):
            raise ValueError("state_or_region must be text")
        return value


class ExtractionResult(BaseModel):
    transcript_original: str = Field(min_length=1)
    transcript_english: str = Field(min_length=1)
    detected_language: str = Field(min_length=2)
    facts: list[ExtractedFact] = Field(default_factory=list)
    needs_clarification: list[str] = Field(default_factory=list)
    model: str | None = None

    @field_validator("facts")
    @classmethod
    def _no_duplicate_fields(cls, facts):
        seen = [f.field for f in facts]
        if len(seen) != len(set(seen)):
            raise ValueError("a field was extracted twice")
        return facts

    def fact_map(self) -> dict[str, ExtractedFact]:
        return {f.field: f for f in self.facts}
