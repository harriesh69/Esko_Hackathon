"""Phase 3 on the real sample, rules only (no LLM cache needed). Sample-specific facts are allowed here."""

import pytest

from esko_brief.pipeline.auditor import audit
from esko_brief.pipeline.classify import classify


@pytest.fixture(scope="module")
def findings(artwork_path, spec_path):
    r = classify(artwork_path, spec_path)
    return audit(r.model, r.elements, r.spec, r.diff)


def _by(findings, check):
    return [f for f in findings if f.check == check]


def test_severities_per_check(findings):
    got = {(f.check, f.severity) for f in findings}
    assert got == {
        ("claim_vegan", "ERROR"),
        ("claim_sugar", "ERROR"),
        ("calories", "ERROR"),
        ("calories", "REVIEW"),
        ("allergen_may_contain", "WARNING"),
        ("percent_dv", "WARNING"),
        ("percent_dv", "REVIEW"),
        ("net_qty_pdp", "WARNING"),
        ("manufacturer", "WARNING"),
        ("foreign_format", "WARNING"),
        ("hidden_content", "WARNING"),
        ("nutrient_order", "REVIEW"),
        ("serving_math", "REVIEW"),
        ("spec_diff", "REVIEW"),
    }


def test_named_facts(findings):
    vegan = _by(findings, "claim_vegan")[0].explanation
    assert "Honey" in vegan and "45mg cholesterol" in vegan
    allergens = _by(findings, "allergen_may_contain")[0].explanation
    assert allergens.startswith("almond, pecan, walnut")
    assert "680 g" in _by(findings, "serving_math")[0].explanation
    assert "16.93 oz" in _by(findings, "net_qty_pdp")[0].explanation
    assert len(_by(findings, "foreign_format")) == 2
    assert all(f.evidence for f in findings)
