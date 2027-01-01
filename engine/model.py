"""Facts, their evidence, and the states a fact can be in.

A fact is only usable by the rules engine when it is confirmed. Candidate values
from an extraction are kept but never evaluated. Two different confirmed values
for the same field are a conflict, and a conflict is never resolved by picking one.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Iterable


class FactState(str, Enum):
    MISSING = "missing"
    CANDIDATE = "candidate"
    CONFIRMED = "confirmed"
    CONFLICT = "conflict"


@dataclass(frozen=True)
class Evidence:
    """Where a value came from: a pinned document, page and quote, or a user statement."""
    kind: str                      # "document" | "user" | "record"
    ref: str                       # source_id, or "user:<session>"
    page: int | None = None
    quote: str | None = None
    document_id: str | None = None
    bbox: tuple[float, float, float, float] | None = None


@dataclass
class Fact:
    field: str
    value: Any = None
    state: FactState = FactState.MISSING
    unit: str | None = None
    period: str | None = None
    evidence: list[Evidence] = field(default_factory=list)
    candidates: list[Any] = field(default_factory=list)
    history: list[Any] = field(default_factory=list)

    def confirm(self, value: Any, evidence: Evidence | None = None) -> "Fact":
        if self.state is FactState.CONFIRMED and value != self.value:
            self.candidates = sorted({*self.candidates, self.value, value}, key=repr)
            self.state = FactState.CONFLICT
            if evidence:
                self.evidence.append(evidence)
            return self
        self.value = value
        self.state = FactState.CONFIRMED
        if evidence:
            self.evidence.append(evidence)
        return self

    def propose(self, value: Any, evidence: Evidence | None = None) -> "Fact":
        """Record an extracted candidate without confirming it."""
        if value is not None and value not in self.candidates:
            self.candidates.append(value)
        if self.state is FactState.MISSING:
            self.state = FactState.CANDIDATE
        if evidence:
            self.evidence.append(evidence)
        return self

    def override(self, value: Any, evidence: Evidence | None = None) -> "Fact":
        """Replace a value deliberately (applicant correction or what-if edit).

        Unlike confirm(), this does not raise a conflict: an explicit edit supersedes
        what was there. The superseded value is kept in history for the audit record.
        """
        if self.state is FactState.CONFIRMED and self.value != value:
            self.history.append(self.value)
        self.value = value
        self.state = FactState.CONFIRMED
        self.candidates = []
        if evidence:
            self.evidence.append(evidence)
        return self

    def mark_conflict(self, *values: Any) -> "Fact":
        self.candidates = sorted({*self.candidates, *values}, key=repr)
        self.state = FactState.CONFLICT
        return self


class FactSet:
    """A named collection of facts, keyed by field name."""

    def __init__(self, facts: Iterable[Fact] | None = None) -> None:
        self._facts: dict[str, Fact] = {}
        for f in facts or []:
            self._facts[f.field] = f

    def get(self, field: str) -> Fact:
        return self._facts.setdefault(field, Fact(field=field))

    def set(self, field: str, value: Any, evidence: Evidence | None = None) -> Fact:
        return self.get(field).confirm(value, evidence)

    def propose(self, field: str, value: Any, evidence: Evidence | None = None) -> Fact:
        return self.get(field).propose(value, evidence)

    def override(self, field: str, value: Any, evidence: Evidence | None = None) -> Fact:
        return self.get(field).override(value, evidence)

    def confirm(self, field: str) -> Fact:
        fact = self.get(field)
        if fact.state is FactState.CANDIDATE and fact.candidates:
            fact.confirm(fact.candidates[-1])
        return fact

    def unset(self, field: str) -> None:
        self._facts[field] = Fact(field=field)

    def confirmed_value(self, field: str) -> Any:
        """Value the engine may use, or None when the fact is not usable."""
        fact = self.get(field)
        return fact.value if fact.state is FactState.CONFIRMED else None

    def snapshot(self) -> dict[str, Any]:
        return {
            f: {"value": fact.value, "state": fact.state.value,
                "unit": fact.unit, "period": fact.period,
                "evidence": [e.__dict__ for e in fact.evidence],
                "candidates": fact.candidates, "history": fact.history}
            for f, fact in sorted(self._facts.items())
        }

    def copy(self) -> "FactSet":
        clone = FactSet()
        for name, fact in self._facts.items():
            clone._facts[name] = Fact(
                field=fact.field, value=fact.value, state=fact.state,
                unit=fact.unit, period=fact.period,
                evidence=list(fact.evidence), candidates=list(fact.candidates),
                history=list(fact.history),
            )
        return clone

    @classmethod
    def from_snapshot(cls, data: dict[str, Any]) -> "FactSet":
        """Rebuild a FactSet from snapshot() output, as stored between requests."""
        restored = cls()
        for name, item in data.items():
            evidence = []
            for raw in item.get("evidence") or []:
                raw = dict(raw)
                if raw.get("bbox") is not None:
                    raw["bbox"] = tuple(raw["bbox"])
                evidence.append(Evidence(**raw))
            restored._facts[name] = Fact(
                field=name,
                value=item.get("value"),
                state=FactState(item.get("state") or FactState.MISSING.value),
                unit=item.get("unit"),
                period=item.get("period"),
                evidence=evidence,
                candidates=list(item.get("candidates") or []),
                history=list(item.get("history") or []),
            )
        return restored
