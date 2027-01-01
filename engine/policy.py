"""Loading and validating a reviewed policy before it can decide anything."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from .operators import OPERATORS


class PolicyError(ValueError):
    """The policy cannot be used: unreviewed, superseded, or internally inconsistent."""


@dataclass
class Clause:
    clause_id: str
    page: int
    quote: str
    boxes: list[list[float]] = field(default_factory=list)
    source_id: str | None = None


@dataclass
class Condition:
    condition_id: str
    statement: str
    clause_id: str
    fields: list[str]
    kind: str = "required"          # required | exception | informational
    operator: str | None = None
    value: Any = None
    reason: str | None = None       # reason code reported when this condition fails
    statement_hi: str | None = None


@dataclass
class Policy:
    scheme_id: str
    scheme_name: str
    jurisdiction: str
    source: dict[str, Any]
    version: dict[str, Any]
    clauses: dict[str, Clause]
    conditions: list[Condition]
    benefit: dict[str, Any] = field(default_factory=dict)

    @property
    def approved(self) -> bool:
        return self.version.get("status") == "approved" and bool(self.version.get("reviewer"))

    @property
    def rule_version(self) -> str:
        return f"{self.scheme_id}:{self.version.get('label', 'unversioned')}"

    def clause(self, clause_id: str) -> Clause:
        try:
            return self.clauses[clause_id]
        except KeyError as exc:
            raise PolicyError(f"unknown clause {clause_id!r}") from exc


def load_policy(path: str, require_approved: bool = False) -> Policy:
    with open(path, encoding="utf-8") as fh:
        raw = json.load(fh)

    clauses = {}
    for c in raw.get("clauses", []):
        if not c.get("quote") or not str(c["quote"]).strip():
            raise PolicyError(f"clause {c.get('clause_id')} has no quote text")
        if not isinstance(c.get("page"), int):
            raise PolicyError(f"clause {c.get('clause_id')} has no page number")
        clauses[c["clause_id"]] = Clause(
            clause_id=c["clause_id"], page=c["page"], quote=c["quote"],
            boxes=c.get("boxes", []), source_id=c.get("source_id"),
        )

    conditions = []
    for cond in raw.get("conditions", []):
        if cond.get("clause_id") not in clauses:
            raise PolicyError(f"condition {cond.get('condition_id')} cites a missing clause")
        if not cond.get("fields"):
            raise PolicyError(f"condition {cond.get('condition_id')} uses no fields")
        op = cond.get("operator")
        if op is not None and op not in OPERATORS:
            raise PolicyError(f"condition {cond.get('condition_id')} uses unknown operator {op!r}")
        kind = cond.get("kind", "required")
        if kind not in {"required", "exception", "informational"}:
            raise PolicyError(f"condition {cond.get('condition_id')} has unknown kind {kind!r}")
        conditions.append(Condition(
            condition_id=cond["condition_id"], statement=cond["statement"],
            clause_id=cond["clause_id"], fields=list(cond["fields"]), kind=kind,
            operator=op, value=cond.get("value"), reason=cond.get("reason"),
            statement_hi=cond.get("statement_hi"),
        ))
    if not conditions:
        raise PolicyError("policy has no conditions")

    policy = Policy(
        scheme_id=raw["scheme_id"], scheme_name=raw["scheme_name"],
        jurisdiction=raw["jurisdiction"], source=raw.get("source", {}),
        version=raw.get("version", {}), clauses=clauses, conditions=conditions,
        benefit=raw.get("benefit", {}),
    )
    if require_approved and not policy.approved:
        raise PolicyError(f"{policy.rule_version} is not approved by a reviewer")
    return policy
