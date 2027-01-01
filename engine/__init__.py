"""Clause rule engine: deterministic eligibility checks over reviewed policy rules."""
from .model import Fact, FactSet, Evidence, FactState
from .policy import Policy, PolicyError, load_policy
from .evaluate import evaluate, Decision, ConditionResult, Verdict

__all__ = [
    "Fact", "FactSet", "Evidence", "FactState",
    "Policy", "PolicyError", "load_policy",
    "evaluate", "Decision", "ConditionResult", "Verdict",
]
