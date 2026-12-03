"""Every check: a firing and a non-firing synthetic case. No PDF needed."""

import pytest

from esko_brief.model.elements import ClassifiedPack, LogicalElement, NutritionRow, NutritionTable
from esko_brief.model.pack_model import PackModel, Panel, SourceInfo
from esko_brief.model.parsers.allergens import parse_allergens
from esko_brief.model.parsers.ingredients import parse_ingredients
from esko_brief.model.parsers.net_qty import parse_quantities
from esko_brief.pipeline.auditor import audit
from esko_brief.rules_loader import load_rules
from esko_brief.spec.spec_diff import DiffResult, SpecDiff
from esko_brief.spec.spec_reader import SpecField, SpecModel

BOX = (0, 0, 10, 10)


def el(kind, text="x", id=None, confidence="RULE", panel="front", visibility="visible", **kw):
    if kind == "ingredients":
        kw["ingredients"] = parse_ingredients(text)
    if kind == "allergen":
        kw["allergens"] = parse_allergens(text)
    if kind == "net_qty":
        kw["quantities"] = parse_quantities(text)
    return LogicalElement(
        id=id or kind,
        kind=kind,
        confidence=confidence,
        text=text,
        bbox=BOX,
        union_bbox=BOX,
        panel_id=panel,
        panel_name=panel,
        visibility=visibility,
        visible=visibility != "hidden",
        **kw,
    )


def table(kind="nutrition_panel_us", rows=(), id=None, visibility="visible", confidence="RULE", **kw):
    """rows: (nutrient, amount, unit[, percent])."""
    rs = [
        NutritionRow(nutrient=r[0], label=r[0], amount=r[1], unit=r[2], percent=r[3] if len(r) > 3 else None)
        for r in rows
    ]
    t = NutritionTable(format="us_fda", rows=rs, **kw)
    return el(kind, id=id, visibility=visibility, confidence=confidence, nutrition=t)


def run(*elements, spec=None, diffs=None, pdp=True):
    panel = Panel(id="front", name="Front", role="main", is_pdp=pdp, polygon=[], bbox=BOX, area=1)
    source = SourceInfo(path="x", sha256="x", page_count=1, page_width=1, page_height=1)
    model = PackModel(source=source, panels=[panel])
    cp = ClassifiedPack(pack_sha256="x", elements=list(elements))
    diff = DiffResult(diffs=diffs) if diffs else None
    return audit(model, cp, spec, diff)


def found(findings, check):
    return [f for f in findings if f.check == check]


def one(findings, check, severity):
    hits = found(findings, check)
    assert len(hits) == 1, (check, findings)
    assert hits[0].severity == severity, hits[0]
    assert hits[0].evidence
    return hits[0]


US = table()  # a US-format panel marks the pack as US
VEGAN = el("dietary", "Suitable for Vegans.")
GELATIN = el("ingredients", "INGREDIENTS: Sugar, Gelatine, Coconut Milk.")


def test_vegan_claim():
    one(run(VEGAN, GELATIN), "claim_vegan", "ERROR")
    plants = el("ingredients", "INGREDIENTS: Coconut Milk, Peanut Butter, Salt.")
    assert not found(run(VEGAN, plants), "claim_vegan")
    cholesterol = table(rows=[("cholesterol", 5, "mg")])
    one(run(VEGAN, plants, cholesterol), "claim_vegan", "ERROR")


def test_ai_evidence_is_review():
    ai_claim = el("claim_text", "Vegan", confidence="AI_SUGGESTED")
    assert one(run(ai_claim, GELATIN), "claim_vegan", "REVIEW").review_reasons
    ai_ingredients = el("ingredients", "INGREDIENTS: Gelatine.", confidence="AI_SUGGESTED")
    one(run(VEGAN, ai_ingredients), "claim_vegan", "REVIEW")
    # an extra AI-identified mark does not weaken a claim that is also printed as text
    mark = el("mark", "", confidence="AI_SUGGESTED", identified_as="Vegan mark")
    f = one(run(VEGAN, mark, GELATIN), "claim_vegan", "ERROR")
    assert mark.id in f.evidence


def test_sugar_claim():
    claim = el("claim_badge", "NO ADDED SUGAR")
    f = one(run(claim, el("ingredients", "INGREDIENTS: Oats, Maple Syrup.")), "claim_sugar", "ERROR")
    assert f.rule_ref and f.verified is False and "rule unverified" in f.explanation
    assert not found(run(claim, el("ingredients", "INGREDIENTS: Oats, Salt.")), "claim_sugar")
    zero = table(rows=[("added_sugars", 0, "g")])
    one(run(zero, el("ingredients", "INGREDIENTS: Cane Sugar.")), "claim_sugar", "ERROR")


def test_allergen_may_contain():
    ing = el("ingredients", "INGREDIENTS: Oats, Cashews.")
    one(run(el("allergen", "May contain cashews."), ing), "allergen_may_contain", "WARNING")
    assert not found(run(el("allergen", "Contains: cashews."), ing), "allergen_may_contain")
    assert not found(run(el("allergen", "May contain sesame."), ing), "allergen_may_contain")


def test_nutrient_order():
    bad = table(rows=[("total_sugars", 20, "g"), ("total_carbohydrate", 10, "g")])
    one(run(bad), "nutrient_order", "ERROR")
    fats = table(rows=[("saturated_fat", 6, "g"), ("trans_fat", 5, "g"), ("total_fat", 10, "g")])
    one(run(fats), "nutrient_order", "ERROR")
    good = table(rows=[("total_sugars", 5, "g"), ("total_carbohydrate", 10, "g")])
    assert not found(run(good), "nutrient_order")


def _energy(kcal, **kw):
    rows = [("energy_kcal", kcal, "kcal"), ("total_fat", 10, "g"), ("total_carbohydrate", 20, "g")]
    return table(rows=[*rows, ("protein", 5, "g")], **kw)  # estimate: 190 kcal


def test_calories():
    one(run(_energy(400)), "calories", "ERROR")
    assert not found(run(_energy(200)), "calories")
    one(run(_energy(400, visibility="hidden", kind="nutrition_table_eu")), "calories", "REVIEW")
    strip = _energy(400, kind="nutrition_strip_eu")  # no basis stated
    one(run(strip), "calories", "REVIEW")


def test_percent_dv():
    one(run(table(rows=[("total_fat", 39, "g", 20)])), "percent_dv", "WARNING")
    assert not found(run(table(rows=[("total_fat", 39, "g", 51)])), "percent_dv")  # within 1 point


def _serving(size, unit="g", count=10):
    return table(servings_per_container=count, serving_size_amount=size, serving_size_unit=unit)


def test_serving_math():
    net = el("net_qty", "500 g")
    one(run(_serving(80), net), "serving_math", "ERROR")
    assert not found(run(_serving(50), net), "serving_math")
    one(run(_serving(80, unit=None), net), "serving_math", "REVIEW")
    one(run(_serving(1, unit="cup"), net), "serving_math", "REVIEW")


def test_net_qty_on_principal_display_panel():
    good = el("net_qty", "NET WT 17.6 OZ (500 g)")
    assert not found(run(good), "net_qty_pdp")
    f = one(run(el("net_qty", "500 g", panel="back")), "net_qty_pdp", "WARNING")
    assert "principal display panel" in f.explanation and "17.64 oz" in f.explanation
    one(run(), "net_qty_pdp", "WARNING")
    one(run(good, pdp=False), "net_qty_pdp", "REVIEW")


def test_net_qty_units_agree():
    one(run(el("net_qty", "NET WT 12 OZ (500 g)")), "net_qty_agreement", "ERROR")
    assert not found(run(el("net_qty", "NET WT 17.6 OZ (500 g)")), "net_qty_agreement")


def test_manufacturer():
    full = el("manufacturer", "Made by Acme Foods, Springfield, IL 62704")
    assert not found(run(US, full), "manufacturer")
    one(run(US, el("manufacturer", "Made by Acme Foods")), "manufacturer", "WARNING")
    one(run(el("manufacturer", "Made by Acme Foods")), "manufacturer", "REVIEW")  # US pack not established


def test_us_pack_from_content_sheet():
    country = SpecField(key="country", label="Country", value="United States", cell="A1")
    spec = SpecModel(path="x", sheet="s", fields=[country])
    one(run(el("manufacturer", "Acme"), spec=spec), "manufacturer", "WARNING")


def test_foreign_format_and_hidden_content():
    eu = table("nutrition_table_eu", visibility="hidden")
    findings = run(US, eu)
    one(findings, "foreign_format", "WARNING")
    one(run(US, el("other_text", "old copy", visibility="hidden")), "hidden_content", "WARNING")
    clean = run(US)
    assert not found(clean, "foreign_format") and not found(clean, "hidden_content")


def _diff(field, kind="DIFF", id="d001", **kw):
    return SpecDiff(id=id, field=field, kind=kind, spec_value="a", artwork_value="b", **kw)


def test_spec_diffs_are_review_except_barcode():
    findings = run(diffs=[_diff("storage"), _diff("upc", id="d002")])
    one(findings, "spec_diff", "REVIEW")
    one(findings, "barcode_mismatch", "ERROR")
    assert not found(run(US, diffs=None), "spec_diff")


def test_covered_diff_is_attached_not_repeated():
    findings = run(_serving(80), el("net_qty", "500 g"), diffs=[_diff("serving_size", "AMBIGUOUS")])
    assert not found(findings, "spec_diff")
    assert found(findings, "serving_math")[0].related_diffs == ["d001"]


def test_verified_regulatory_rule_may_be_error(monkeypatch):
    check = load_rules("checks.yaml")["checks"]["percent_dv"]
    monkeypatch.setitem(check, "verified", True)
    one(run(table(rows=[("total_fat", 39, "g", 20)])), "percent_dv", "ERROR")


@pytest.mark.parametrize("name", list(load_rules("checks.yaml")["checks"]))
def test_every_regulatory_check_cites_a_section(name):
    check = load_rules("checks.yaml")["checks"][name]
    assert check["verified"] is False
    if check["basis"] == "regulatory":
        assert check["cfr"]
