"""Deterministic evaluation of confirmed facts against reviewed rules.

Rules for the three outcomes:
  * a required condition that fails makes the applicant likely ineligible, and the
    failing condition is the decisive one;
  * a condition that cannot be decided (missing fact, conflicting facts, a value that
    cannot be compared) makes the result needs_review - never a pass, never a fail;
  * an exception that is unknown also forces needs_review, because an unresolved
    exception could change the answer.
No default value is ever substituted for a missing fact.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from .model import FactSet, FactState
from .operators import OPERATORS, Uncomparable
from .policy import Condition, Policy, PolicyError


class Verdict(str, Enum):
    LIKELY_ELIGIBLE = "likely_eligible"
    LIKELY_INELIGIBLE = "likely_ineligible"
    NEEDS_REVIEW = "needs_review"


class Outcome(str, Enum):
    PASS = "pass"
    FAIL = "fail"
    UNKNOWN = "unknown"


REASON_MISSING = "missing_fact"
REASON_UNCONFIRMED = "unconfirmed_fact"
REASON_CONFLICT = "conflicting_facts"
REASON_UNCOMPARABLE = "value_not_comparable"
REASON_EXCEPTION = "exception_applies"
REASON_EXCEPTION_UNRESOLVED = "exception_unresolved"
REASON_CONDITION_FAILED = "condition_failed"


@dataclass
class ConditionResult:
    condition_id: str
    statement: str
    clause_id: str
    kind: str
    outcome: Outcome
    reason_code: str | None
    used_facts: dict[str, dict[str, Any]] = field(default_factory=dict)


@dataclass
class Decision:
    verdict: Verdict
    scheme_id: str
    rule_version: str
    conditions: list[ConditionResult]
    decisive_conditions: list[str] = field(default_factory=list)
    missing_fields: list[str] = field(default_factory=list)
    unconfirmed_fields: list[str] = field(default_factory=list)
    conflicting_fields: list[str] = field(default_factory=list)
    input_snapshot: dict[str, Any] = field(default_factory=dict)
    benefit: dict[str, Any] = field(default_factory=dict)

    @property
    def reason_codes(self) -> list[str]:
        # informational conditions never decide anything, so their gaps are not reasons
        return sorted({c.reason_code for c in self.conditions
                       if c.reason_code and c.kind != "informational"})

    def clause_ids(self) -> list[str]:
        return [c.clause_id for c in self.conditions]

    def to_dict(self) -> dict[str, Any]:
        return {
            "verdict": self.verdict.value,
            "scheme_id": self.scheme_id,
            "rule_version": self.rule_version,
            "conditions": [
                {"condition_id": c.condition_id, "statement": c.statement,
                 "clause_id": c.clause_id, "kind": c.kind,
                 "outcome": c.outcome.value, "reason_code": c.reason_code,
                 "used_facts": c.used_facts}
                for c in self.conditions
            ],
            "decisive_conditions": self.decisive_conditions,
            "missing_fields": self.missing_fields,
            "unconfirmed_fields": self.unconfirmed_fields,
            "conflicting_fields": self.conflicting_fields,
            "input_snapshot": self.input_snapshot,
            "benefit": self.benefit,
            "reason_codes": self.reason_codes,
        }


def _evaluate_condition(cond: Condition, facts: FactSet) -> ConditionResult:
    used: dict[str, dict[str, Any]] = {}
    unknowns: list[tuple[str, str]] = []

    for name in cond.fields:
        fact = facts.get(name)
        used[name] = {"state": fact.state.value, "value": fact.value if fact.state is FactState.CONFIRMED else None}
        if fact.state is FactState.CONFLICT:
            unknowns.append((REASON_CONFLICT, name))
        elif fact.state is FactState.CANDIDATE:
            unknowns.append((REASON_UNCONFIRMED, name))
        elif fact.state is not FactState.CONFIRMED:
            unknowns.append((REASON_MISSING, name))

    if unknowns:
        reason = unknowns[0][0]
        return ConditionResult(cond.condition_id, cond.statement, cond.clause_id,
                               cond.kind, Outcome.UNKNOWN, reason, used)

    values = [facts.confirmed_value(name) for name in cond.fields]

    if cond.operator is None:
        # A condition with no operator is a factual predicate: every named fact must be true.
        if not all(v is True for v in values):
            return ConditionResult(cond.condition_id, cond.statement, cond.clause_id,
                                   cond.kind, Outcome.FAIL, cond.reason or REASON_CONDITION_FAILED, used)
        return ConditionResult(cond.condition_id, cond.statement, cond.clause_id,
                               cond.kind, Outcome.PASS, None, used)

    op = OPERATORS[cond.operator]
    try:
        ok = op(values[0], cond.value) if len(values) == 1 else op(values, cond.value)
    except Uncomparable:
        return ConditionResult(cond.condition_id, cond.statement, cond.clause_id,
                               cond.kind, Outcome.UNKNOWN, REASON_UNCOMPARABLE, used)

    if ok:
        return ConditionResult(cond.condition_id, cond.statement, cond.clause_id,
                               cond.kind, Outcome.PASS, None, used)
    return ConditionResult(cond.condition_id, cond.statement, cond.clause_id,
                           cond.kind, Outcome.FAIL, cond.reason or REASON_CONDITION_FAILED, used)


def evaluate(policy: Policy, facts: FactSet, require_approved: bool = True) -> Decision:
    if require_approved and not policy.approved:
        raise PolicyError(f"{policy.rule_version} is not approved by a reviewer")

    results = [_evaluate_condition(c, facts) for c in policy.conditions]
    by_id = {c.condition_id: c for c in policy.conditions}

    failing_required = [r for r in results if r.kind == "required" and r.outcome is Outcome.FAIL]
    unknown_required = [r for r in results if r.kind == "required" and r.outcome is Outcome.UNKNOWN]
    unknown_exceptions = [r for r in results if r.kind == "exception" and r.outcome is Outcome.UNKNOWN]
    applying_exceptions = [r for r in results if r.kind == "exception" and r.outcome is Outcome.PASS]

    missing, unconfirmed, conflicting = [], [], []
    for r in results:
        if r.kind == "informational":
            continue
        for name, info in r.used_facts.items():
            if info["state"] == FactState.MISSING.value:
                missing.append(name)
            elif info["state"] == FactState.CANDIDATE.value:
                unconfirmed.append(name)
            elif info["state"] == FactState.CONFLICT.value:
                conflicting.append(name)

    if applying_exceptions:
        verdict = Verdict.LIKELY_INELIGIBLE
        decisive = [r.condition_id for r in applying_exceptions]
        for r in applying_exceptions:
            r.reason_code = REASON_EXCEPTION
    elif failing_required:
        verdict = Verdict.LIKELY_INELIGIBLE
        decisive = [r.condition_id for r in failing_required]
    elif unknown_required or unknown_exceptions:
        verdict = Verdict.NEEDS_REVIEW
        decisive = [r.condition_id for r in unknown_required + unknown_exceptions]
    else:
        verdict = Verdict.LIKELY_ELIGIBLE
        decisive = []

    return Decision(
        verdict=verdict, scheme_id=policy.scheme_id, rule_version=policy.rule_version,
        conditions=results, decisive_conditions=decisive,
        missing_fields=sorted(set(missing)), unconfirmed_fields=sorted(set(unconfirmed)),
        conflicting_fields=sorted(set(conflicting)),
        input_snapshot=facts.snapshot(), benefit=policy.benefit,
    )
