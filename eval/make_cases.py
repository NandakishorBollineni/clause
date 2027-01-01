"""Generate the 200-case evaluation set.

Expectations are derived from the clause rules, not from model output, and every case
records which category it belongs to. Boundary and ambiguity cases are enumerated by hand
below so the set is not just the rule table restated.
"""
import json
import random
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "eval" / "cases.jsonl"

SCHEMES = {
    "nsap-nfbs": {"required": ["breadwinner_deceased", "breadwinner_age_at_death", "bpl_status"]},
    "nsap-ignwps": {"required": ["applicant_is_widow", "applicant_age", "bpl_status"]},
    "nsap-ignoaps": {"required": ["applicant_age", "bpl_status"]},
}


def case(cid, category, scheme, facts, expected, note=""):
    return {"case_id": cid, "category": category, "scheme": scheme, "facts": facts,
            "expected": expected, "note": note}


def main() -> None:
    random.seed(20270102)
    cases = []
    n = 0

    # 50 threshold cases: values below, at, inside and above every numeric boundary
    grids = {
        "nsap-nfbs": ("breadwinner_age_at_death", [16, 17, 18, 19, 30, 45, 58, 59, 60, 61],
                      lambda v: 18 <= v <= 59),
        "nsap-ignwps": ("applicant_age", [38, 39, 40, 41, 55, 78, 79, 80, 81],
                        lambda v: 40 <= v <= 79),
        "nsap-ignoaps": ("applicant_age", [57, 58, 59, 60, 61, 70, 79, 80, 95],
                         lambda v: v >= 60),
    }
    counts = {"nsap-nfbs": 18, "nsap-ignwps": 17, "nsap-ignoaps": 15}
    for scheme, (field, values, inside) in grids.items():
        for i in range(counts[scheme]):
            value = values[i % len(values)]
            n += 1
            facts = {"breadwinner_deceased": True, "bpl_status": True, "applicant_is_widow": True,
                     "breadwinner_age_at_death": 45, "applicant_age": 55}
            facts[field] = value
            cases.append(case(f"t{n:03d}", "threshold", scheme, facts,
                              "likely_eligible" if inside(value) else "likely_ineligible",
                              f"{field}={value}"))

    # 35 missing-fact cases: drop required facts, alone and in pairs
    for scheme, meta in SCHEMES.items():
        for field in meta["required"]:
            for variant in range(3):
                n += 1
                facts = {"breadwinner_deceased": True, "bpl_status": True, "applicant_is_widow": True,
                         "breadwinner_age_at_death": 45, "applicant_age": 70 if scheme == "nsap-ignoaps" else 55}
                facts.pop(field, None)
                if variant == 1:
                    facts[field] = None
                cases.append(case(f"m{n:03d}", "missing", scheme, facts, "needs_review",
                                  f"{field} absent, variant {variant}"))

    # 30 conflicting-evidence cases
    for scheme, meta in SCHEMES.items():
        for field in meta["required"]:
            for variant in range(3):
                n += 1
                facts = {"breadwinner_deceased": True, "bpl_status": True, "applicant_is_widow": True,
                         "breadwinner_age_at_death": 45, "applicant_age": 70 if scheme == "nsap-ignoaps" else 55}
                facts[field] = {"conflict": True, "values": [40 + variant, 60 + variant]}
                cases.append(case(f"c{n:03d}", "conflict", scheme, facts, "needs_review",
                                  f"{field} has two values"))

    # 11 missing-pair cases and 6 conflict-pair cases to reach the planned mix
    pairs_missing = [("nsap-nfbs", ("breadwinner_age_at_death", "bpl_status")),
                     ("nsap-nfbs", ("breadwinner_deceased", "bpl_status")),
                     ("nsap-ignwps", ("applicant_age", "bpl_status")),
                     ("nsap-ignwps", ("applicant_is_widow", "applicant_age")),
                     ("nsap-ignoaps", ("applicant_age", "bpl_status"))]
    for i in range(11):
        scheme, pair = pairs_missing[i % len(pairs_missing)]
        n += 1
        facts = {"breadwinner_deceased": True, "bpl_status": True, "applicant_is_widow": True,
                 "breadwinner_age_at_death": 45, "applicant_age": 70 if scheme == "nsap-ignoaps" else 55}
        for f in pair:
            facts.pop(f, None)
        cases.append(case(f"m{n:03d}", "missing", scheme, facts, "needs_review",
                          f"{' and '.join(pair)} absent"))

    pairs_conflict = [("nsap-nfbs", ("breadwinner_age_at_death", "bpl_status")),
                      ("nsap-ignwps", ("applicant_age", "bpl_status")),
                      ("nsap-ignoaps", ("applicant_age", "bpl_status"))]
    for i in range(6):
        scheme, pair = pairs_conflict[i % len(pairs_conflict)]
        n += 1
        facts = {"breadwinner_deceased": True, "bpl_status": True, "applicant_is_widow": True,
                 "breadwinner_age_at_death": 45, "applicant_age": 70 if scheme == "nsap-ignoaps" else 55}
        for f in pair:
            facts[f] = {"conflict": True, "values": [1, 2]}
        cases.append(case(f"c{n:03d}", "conflict", scheme, facts, "needs_review",
                          f"{' and '.join(pair)} conflict"))

    # 60 routine cases, all facts present and in range
    for i in range(60):
        n += 1
        scheme = list(SCHEMES)[i % 3]
        facts = {"breadwinner_deceased": True, "bpl_status": True, "applicant_is_widow": True,
                 "breadwinner_age_at_death": random.randint(18, 59),
                 "applicant_age": random.choice([random.randint(40, 79), random.randint(60, 90)])}
        expected = "likely_eligible"
        if scheme == "nsap-ignwps" and not 40 <= facts["applicant_age"] <= 79:
            expected = "likely_ineligible"
        if scheme == "nsap-ignoaps" and facts["applicant_age"] < 60:
            expected = "likely_ineligible"
        cases.append(case(f"r{n:03d}", "routine", scheme, facts, expected))

    # 25 ambiguity cases: a rule question the engine cannot settle from facts alone
    for i in range(25):
        n += 1
        scheme = list(SCHEMES)[i % 3]
        facts = {"breadwinner_deceased": True, "bpl_status": None, "applicant_is_widow": True,
                 "breadwinner_age_at_death": 45, "applicant_age": 70 if scheme == "nsap-ignoaps" else 55}
        cases.append(case(f"a{n:03d}", "ambiguous", scheme, facts, "needs_review",
                          "BPL status is list-based and cannot be computed from income"))

    from collections import Counter
    got = Counter(c["category"] for c in cases)
    target = {"routine": 60, "threshold": 50, "missing": 35, "conflict": 30, "ambiguous": 25}
    assert got == target, f"case mix is {dict(got)}, wanted {target}"

    with OUT.open("w", encoding="utf-8") as fh:
        for c in cases:
            fh.write(json.dumps(c, ensure_ascii=False) + "\n")
    print(f"wrote {len(cases)} cases to {OUT}")
    print(dict(got))


if __name__ == "__main__":
    main()
