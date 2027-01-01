import copy

import pytest

from engine import FactSet, evaluate, load_policy
from engine.evaluate import (Outcome, REASON_CONFLICT, REASON_MISSING, REASON_UNCOMPARABLE,
                             REASON_UNCONFIRMED, Verdict)
from engine.policy import Condition, Policy, PolicyError


def facts(**kwargs) -> FactSet:
    fs = FactSet()
    for name, value in kwargs.items():
        fs.set(name, value)
    return fs


def base_facts(**overrides) -> FactSet:
    data = {"breadwinner_deceased": True, "breadwinner_age_at_death": 45,
            "bpl_status": True, "applicant_is_surviving_head": True}
    data.update(overrides)
    return facts(**{k: v for k, v in data.items() if v is not None})


def test_eligible_when_every_condition_passes(approved_policy):
    decision = evaluate(approved_policy, base_facts())
    assert decision.verdict is Verdict.LIKELY_ELIGIBLE
    assert decision.reason_codes == []
    assert decision.benefit["amount_inr"] == 20000


@pytest.mark.parametrize("age,verdict", [(18, Verdict.LIKELY_ELIGIBLE), (59, Verdict.LIKELY_ELIGIBLE),
                                         (17, Verdict.LIKELY_INELIGIBLE), (60, Verdict.LIKELY_INELIGIBLE)])
def test_age_boundaries_are_inclusive(approved_policy, age, verdict):
    assert evaluate(approved_policy, base_facts(breadwinner_age_at_death=age)).verdict is verdict


def test_age_failure_is_decisive(approved_policy):
    decision = evaluate(approved_policy, base_facts(breadwinner_age_at_death=61))
    assert decision.decisive_conditions == ["nfbs.age_at_death"]
    failed = [c for c in decision.conditions if c.outcome is Outcome.FAIL]
    assert [c.condition_id for c in failed] == ["nfbs.age_at_death"]
    assert failed[0].clause_id == "nfbs.c1.loss_and_age"


def test_missing_age_needs_review_not_a_pass(approved_policy):
    decision = evaluate(approved_policy, base_facts(breadwinner_age_at_death=None))
    assert decision.verdict is Verdict.NEEDS_REVIEW
    assert decision.missing_fields == ["breadwinner_age_at_death"]
    assert REASON_MISSING in decision.reason_codes
    assert decision.decisive_conditions == ["nfbs.age_at_death"]


def test_missing_bpl_needs_review(approved_policy):
    decision = evaluate(approved_policy, base_facts(bpl_status=None))
    assert decision.verdict is Verdict.NEEDS_REVIEW
    assert "bpl_status" in decision.missing_fields


def test_zero_is_not_substituted_for_a_missing_amount(approved_policy):
    # The plan's rule: a missing amount stays unknown even when zero would pass.
    policy = copy.deepcopy(approved_policy)
    policy.conditions = [Condition(condition_id="income.test", statement="Household income is below the line",
                                   clause_id="nfbs.c1.loss_and_age", fields=["monthly_income"],
                                   operator="lte", value=10000)]
    decision = evaluate(policy, facts())
    assert decision.verdict is Verdict.NEEDS_REVIEW
    assert decision.conditions[0].used_facts["monthly_income"]["value"] is None


def test_conflicting_values_need_review(approved_policy):
    fs = base_facts()
    fs.set("breadwinner_age_at_death", 45)
    fs.set("breadwinner_age_at_death", 52)
    decision = evaluate(approved_policy, fs)
    assert decision.verdict is Verdict.NEEDS_REVIEW
    assert decision.conflicting_fields == ["breadwinner_age_at_death"]
    assert REASON_CONFLICT in decision.reason_codes


def test_no_breadwinner_death_is_ineligible(approved_policy):
    decision = evaluate(approved_policy, base_facts(breadwinner_deceased=False))
    assert decision.verdict is Verdict.LIKELY_INELIGIBLE
    assert decision.decisive_conditions == ["nfbs.death"]


def test_unknown_death_needs_review(approved_policy):
    decision = evaluate(approved_policy, base_facts(breadwinner_deceased=None))
    assert decision.verdict is Verdict.NEEDS_REVIEW


def test_candidate_value_is_never_evaluated(approved_policy):
    fs = base_facts()
    fs.unset("breadwinner_age_at_death")
    fs.propose("breadwinner_age_at_death", 45)   # extracted but not confirmed
    decision = evaluate(approved_policy, fs)
    assert decision.verdict is Verdict.NEEDS_REVIEW
    assert decision.conditions[1].used_facts["breadwinner_age_at_death"]["state"] == "candidate"
    assert decision.unconfirmed_fields == ["breadwinner_age_at_death"]
    assert decision.missing_fields == []
    assert REASON_UNCONFIRMED in decision.reason_codes


def test_text_age_is_uncomparable_not_a_pass(approved_policy):
    decision = evaluate(approved_policy, base_facts(breadwinner_age_at_death="45"))
    assert decision.verdict is Verdict.NEEDS_REVIEW
    assert REASON_UNCOMPARABLE in decision.reason_codes


def test_draft_policy_cannot_decide(draft_policy):
    with pytest.raises(PolicyError):
        evaluate(draft_policy, base_facts())


def test_informational_condition_never_blocks(approved_policy):
    decision = evaluate(approved_policy, base_facts(applicant_is_surviving_head=None))
    assert decision.verdict is Verdict.LIKELY_ELIGIBLE
    payee = [c for c in decision.conditions if c.condition_id == "nfbs.payee"][0]
    assert payee.kind == "informational" and payee.outcome is Outcome.UNKNOWN


def test_unknown_exception_forces_review(approved_policy):
    policy = copy.deepcopy(approved_policy)
    policy.conditions = list(policy.conditions) + [
        Condition(condition_id="nfbs.exception.other_pension",
                  statement="The household already receives another pension for the same person.",
                  clause_id="nfbs.c1.loss_and_age", fields=["other_pension_same_person"],
                  kind="exception")]
    decision = evaluate(policy, base_facts())
    assert decision.verdict is Verdict.NEEDS_REVIEW
    assert "nfbs.exception.other_pension" in decision.decisive_conditions


def test_applying_exception_makes_ineligible(approved_policy):
    policy = copy.deepcopy(approved_policy)
    policy.conditions = list(policy.conditions) + [
        Condition(condition_id="nfbs.exception.other_pension",
                  statement="The household already receives another pension for the same person.",
                  clause_id="nfbs.c1.loss_and_age", fields=["other_pension_same_person"],
                  kind="exception")]
    decision = evaluate(policy, base_facts(other_pension_same_person=True))
    assert decision.verdict is Verdict.LIKELY_INELIGIBLE


def test_decision_record_is_reproducible(approved_policy):
    fs = base_facts()
    first = evaluate(approved_policy, fs)
    second = evaluate(approved_policy, fs.copy())
    assert first.to_dict() == second.to_dict()
    assert first.rule_version == "nsap-nfbs:v1-test"
    assert first.input_snapshot["breadwinner_age_at_death"]["value"] == 45


def test_condition_citing_missing_clause_is_rejected(tmp_path, draft_policy_path):
    import json
    raw = json.loads(draft_policy_path.read_text(encoding="utf-8"))
    raw["conditions"][0]["clause_id"] = "does.not.exist"
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps(raw), encoding="utf-8")
    with pytest.raises(PolicyError):
        load_policy(str(bad))


def test_what_if_edit_is_an_override_not_a_conflict(approved_policy):
    fs = base_facts()
    fs.override("breadwinner_age_at_death", 60)
    decision = evaluate(approved_policy, fs)
    assert decision.verdict is Verdict.LIKELY_INELIGIBLE
    assert decision.input_snapshot["breadwinner_age_at_death"]["history"] == [45]


def test_what_if_does_not_touch_the_original(approved_policy):
    fs = base_facts()
    original = evaluate(approved_policy, fs)
    trial = fs.copy()
    trial.override("breadwinner_age_at_death", 60)   # what-if edit, not new evidence
    changed = evaluate(approved_policy, trial)
    assert original.verdict is Verdict.LIKELY_ELIGIBLE
    assert changed.verdict is Verdict.LIKELY_INELIGIBLE
    assert evaluate(approved_policy, fs).verdict is Verdict.LIKELY_ELIGIBLE
