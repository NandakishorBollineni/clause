"""Every pinned policy must behave the same way at its own boundaries."""
import pytest

from engine import FactSet, evaluate, load_policy
from engine.evaluate import Verdict
from engine.policy import PolicyError

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def approved(scheme: str):
    policy = load_policy(str(ROOT / "policies" / f"{scheme}.json"))
    policy.version = {**policy.version, "label": "v1-test", "status": "approved",
                      "reviewer": "test-reviewer"}
    return policy


def facts(**kw) -> FactSet:
    fs = FactSet()
    for k, v in kw.items():
        if v is not None:
            fs.set(k, v)
    return fs


@pytest.mark.parametrize("age,verdict", [(40, Verdict.LIKELY_ELIGIBLE), (79, Verdict.LIKELY_ELIGIBLE),
                                         (39, Verdict.LIKELY_INELIGIBLE), (80, Verdict.LIKELY_INELIGIBLE)])
def test_ignwps_age_band(age, verdict):
    policy = approved("nsap-ignwps")
    d = evaluate(policy, facts(applicant_is_widow=True, applicant_age=age, bpl_status=True))
    assert d.verdict is verdict


def test_ignwps_requires_widow_status():
    d = evaluate(approved("nsap-ignwps"), facts(applicant_is_widow=False, applicant_age=50, bpl_status=True))
    assert d.verdict is Verdict.LIKELY_INELIGIBLE
    assert d.decisive_conditions == ["ignwps.widow"]


def test_ignwps_missing_age_pauses():
    d = evaluate(approved("nsap-ignwps"), facts(applicant_is_widow=True, bpl_status=True))
    assert d.verdict is Verdict.NEEDS_REVIEW
    assert d.missing_fields == ["applicant_age"]


@pytest.mark.parametrize("age,verdict", [(60, Verdict.LIKELY_ELIGIBLE), (95, Verdict.LIKELY_ELIGIBLE),
                                         (59, Verdict.LIKELY_INELIGIBLE)])
def test_ignoaps_age_threshold(age, verdict):
    d = evaluate(approved("nsap-ignoaps"), facts(applicant_age=age, bpl_status=True))
    assert d.verdict is verdict


def test_ignoaps_benefit_tier_is_reported():
    policy = approved("nsap-ignoaps")
    assert policy.benefit["amount_inr"] == 200
    assert policy.benefit["enhanced_above_age"] == 80


def test_each_policy_is_still_a_draft_on_disk():
    for scheme in ("nsap-nfbs", "nsap-ignwps", "nsap-ignoaps"):
        policy = load_policy(str(ROOT / "policies" / f"{scheme}.json"))
        assert policy.version["status"] == "draft"
        with pytest.raises(PolicyError):
            evaluate(policy, facts())


def test_all_three_schemes_share_one_jurisdiction_and_source():
    policies = [load_policy(str(ROOT / "policies" / f"{s}.json"))
                for s in ("nsap-nfbs", "nsap-ignwps", "nsap-ignoaps")]
    assert {p.jurisdiction for p in policies} == {"IN"}
    assert len({p.source["sha256"] for p in policies}) == 1
