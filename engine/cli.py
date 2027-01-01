"""Run one case against a policy and print the decision record as JSON.

    python3 -m engine.cli policies/nsap-nfbs.json cases/eligible.json [--allow-draft]

Facts file format: {"field": value, ...} or {"field": {"value": v, "state": "confirmed"|"candidate"|"conflict"}}
"""
from __future__ import annotations

import argparse
import json
import sys

from .evaluate import evaluate
from .model import FactSet
from .policy import load_policy


def load_facts(path: str) -> FactSet:
    raw = json.load(open(path, encoding="utf-8"))
    fs = FactSet()
    for name, value in raw.items():
        if isinstance(value, dict) and "state" in value:
            fact = fs.get(name)
            if value["state"] == "candidate":
                fact.propose(value.get("value"))
            elif value["state"] == "conflict":
                fact.mark_conflict(value.get("value"), value.get("other"))
            elif value.get("value") is not None:
                fact.confirm(value["value"])
        elif value is not None:
            fs.set(name, value)
    return fs


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("policy")
    parser.add_argument("facts")
    parser.add_argument("--allow-draft", action="store_true",
                        help="evaluate a policy that has no reviewer sign-off (never for a real decision)")
    args = parser.parse_args(argv)

    policy = load_policy(args.policy, require_approved=not args.allow_draft)
    decision = evaluate(policy, load_facts(args.facts), require_approved=not args.allow_draft)
    json.dump(decision.to_dict(), sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
