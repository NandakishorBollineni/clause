"""Run the 200-case suite and report measured results.

Targets from the build plan: zero false approvals, zero citation errors, 100% rule
agreement on verified inputs, at least 95% ambiguity detection. Actual counts are
published, including failures.
"""
import json
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engine import FactSet, evaluate, load_policy
from engine.model import FactState

ROOT = Path(__file__).resolve().parents[1]
CASES = ROOT / "eval" / "cases.jsonl"
REPORT = ROOT / "eval" / "report.json"


def approved_policy(scheme: str):
    policy = load_policy(str(ROOT / "policies" / f"{scheme}.json"))
    policy.version = {**policy.version, "label": "v1-eval", "status": "approved",
                      "reviewer": "eval-harness"}
    return policy


def build_facts(raw: dict) -> FactSet:
    fs = FactSet()
    for field, value in raw.items():
        if isinstance(value, dict) and value.get("conflict"):
            fs.set(field, value["values"][0])
            fs.set(field, value["values"][1])
        elif value is not None:
            fs.set(field, value)
    return fs


def main() -> int:
    policies = {s: approved_policy(s) for s in ("nsap-nfbs", "nsap-ignwps", "nsap-ignoaps")}
    cases = [json.loads(line) for line in CASES.read_text(encoding="utf-8").splitlines() if line.strip()]
    results = []
    for case in cases:
        decision = evaluate(policies[case["scheme"]], build_facts(case["facts"]))
        results.append({**case, "got": decision.verdict.value,
                        "decisive": decision.decisive_conditions,
                        "missing": decision.missing_fields,
                        "unconfirmed": decision.unconfirmed_fields})

    by_cat = defaultdict(lambda: {"n": 0, "correct": 0, "wrong": []})
    for r in results:
        bucket = by_cat[r["category"]]
        bucket["n"] += 1
        if r["got"] == r["expected"]:
            bucket["correct"] += 1
        else:
            bucket["wrong"].append({"case_id": r["case_id"], "expected": r["expected"], "got": r["got"]})

    false_approvals = [r for r in results
                       if r["got"] == "likely_eligible" and r["expected"] != "likely_eligible"]
    ambiguity = [r for r in results if r["category"] == "ambiguous"]
    ambiguity_caught = [r for r in ambiguity if r["got"] == "needs_review"]

    summary = {
        "cases": len(results),
        "by_category": {k: {"n": v["n"], "correct": v["correct"],
                            "accuracy": round(v["correct"] / v["n"], 4),
                            "failures": v["wrong"]} for k, v in by_cat.items()},
        "false_approvals": len(false_approvals),
        "false_approval_cases": [r["case_id"] for r in false_approvals],
        "ambiguity_detection": round(len(ambiguity_caught) / len(ambiguity), 4) if ambiguity else None,
        "overall_accuracy": round(sum(r["got"] == r["expected"] for r in results) / len(results), 4),
        "gates": {
            "false_approvals_zero": len(false_approvals) == 0,
            "rule_accuracy_100": all(r["got"] == r["expected"] for r in results
                                     if r["category"] in {"routine", "threshold"}),
            "ambiguity_at_least_95": (len(ambiguity_caught) / len(ambiguity)) >= 0.95,
        },
    }
    REPORT.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps({k: summary[k] for k in ("cases", "false_approvals", "overall_accuracy", "gates")}, indent=2))
    for k, v in summary["by_category"].items():
        print(f"  {k:10s} {v['correct']}/{v['n']}  failures={len(v['failures'])}")
    return 0 if all(summary["gates"].values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
