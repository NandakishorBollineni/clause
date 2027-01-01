"""The evaluation suite must pass its gates on every run.

Caveat that belongs with these numbers: the cases are generated from the same rules the
engine implements, so a pass proves the implementation matches the rule table, not that the
rule table matches the clauses. Clause agreement is covered separately by the human review
step and by tests/test_clauses.py, which re-reads the PDF.
"""
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_eval_suite_passes_its_gates():
    result = subprocess.run([sys.executable, str(ROOT / "eval" / "run_eval.py")],
                            capture_output=True, text=True, cwd=ROOT)
    assert result.returncode == 0, result.stdout + result.stderr
    report = json.loads((ROOT / "eval" / "report.json").read_text(encoding="utf-8"))
    assert report["cases"] == 200
    assert report["false_approvals"] == 0
    assert report["gates"]["rule_accuracy_100"]
    assert report["gates"]["ambiguity_at_least_95"]


def test_case_mix_matches_the_plan():
    report = json.loads((ROOT / "eval" / "report.json").read_text(encoding="utf-8"))
    mix = {k: v["n"] for k, v in report["by_category"].items()}
    assert mix == {"threshold": 50, "missing": 35, "conflict": 30, "routine": 60, "ambiguous": 25}
