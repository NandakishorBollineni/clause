"""The intake layer must not invent, and must not let an unconfirmed value decide."""
import pytest
from pydantic import ValidationError

from intake.gemini import _coerce
from intake.review import build_review
from intake.schema import ExtractedFact, ExtractionResult


def extraction(**overrides) -> ExtractionResult:
    base = dict(
        transcript_original="मेरे पति की मृत्यु हो गई है।",
        transcript_english="My husband has died.",
        detected_language="hi",
        facts=[ExtractedFact(field="breadwinner_deceased", value=True, confidence=0.9,
                             spoken_quote="मेरे पति की मृत्यु हो गई है")],
        needs_clarification=["Do you have a BPL card?"],
    )
    base.update(overrides)
    return ExtractionResult(**base)


def test_fact_without_a_quote_is_rejected():
    with pytest.raises(ValidationError):
        ExtractedFact(field="bpl_status", value=True, confidence=0.9, spoken_quote="")


def test_boolean_field_rejects_text():
    with pytest.raises(ValidationError):
        ExtractedFact(field="bpl_status", value="yes", confidence=0.9, spoken_quote="x")


def test_age_must_be_a_whole_number_in_range():
    with pytest.raises(ValidationError):
        ExtractedFact(field="breadwinner_age_at_death", value=45.5, confidence=0.9, spoken_quote="x")
    with pytest.raises(ValidationError):
        ExtractedFact(field="breadwinner_age_at_death", value=150, confidence=0.9, spoken_quote="x")


def test_duplicate_field_is_rejected():
    fact = ExtractedFact(field="bpl_status", value=True, confidence=0.9, spoken_quote="x")
    with pytest.raises(ValidationError):
        extraction(facts=[fact, fact])


def test_string_booleans_are_coerced_and_junk_becomes_null():
    raw = {"facts": [
        {"field": "bpl_status", "value": "true"},
        {"field": "breadwinner_deceased", "value": "maybe"},
        {"field": "children_count", "value": "2"},
        {"field": "breadwinner_age_at_death", "value": "forty"},
    ]}
    out = _coerce(raw)
    values = {f["field"]: f["value"] for f in out["facts"]}
    assert values == {"bpl_status": True, "breadwinner_deceased": None,
                      "children_count": 2, "breadwinner_age_at_death": None}


def test_review_marks_required_fields_missing():
    review = build_review(extraction(), required_fields=["breadwinner_deceased", "bpl_status"])
    assert [f.field for f in review.missing_required()] == ["bpl_status"]
    assert [f.field for f in review.unconfirmed_required()] == ["breadwinner_deceased"]
    assert {f.field for f in review.blocking_fields()} == {"bpl_status", "breadwinner_deceased"}
    assert any("BPL" in q for q in review.questions)


def test_unconfirmed_facts_do_not_reach_the_engine():
    review = build_review(extraction(), required_fields=["breadwinner_deceased"])
    fs = review.to_factset()
    assert fs.confirmed_value("breadwinner_deceased") is None


def test_confirming_an_edited_value_overrides_the_extraction():
    review = build_review(extraction(), required_fields=["breadwinner_deceased", "breadwinner_age_at_death"])
    review.edit("breadwinner_age_at_death", 52)
    review.confirm_all_extracted()
    fs = review.to_factset()
    assert fs.confirmed_value("breadwinner_age_at_death") == 52
    assert fs.confirmed_value("breadwinner_deceased") is True
    assert fs.confirmed_value("bpl_status") is None


def test_extraction_confidence_is_kept_for_the_reviewer():
    review = build_review(extraction(), required_fields=["breadwinner_deceased"])
    field = review.get("breadwinner_deceased")
    assert field.confidence == 0.9
    assert field.spoken_quote.startswith("मेरे")
