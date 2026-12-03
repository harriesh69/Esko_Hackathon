"""Phase 2 on the real sample: facts the user checked against the carton (counts confirmed 2026-12-02).

Named facts are preferred over total element counts, which may change with refactors. This module and
test_sample_artwork.py are the only places allowed to contain sample-specific values.
"""

import pytest

from esko_brief.pdf_util import iou
from esko_brief.pipeline.classify import classify
from esko_brief.text_norm import normalize


@pytest.fixture(scope="module")
def r(artwork_path, spec_path):
    return classify(artwork_path, spec_path, use_cache=False)


def _one(r, kind):
    hits = r.elements.of_kind(kind)
    assert len(hits) == 1, f"expected one {kind}, got {len(hits)}"
    return hits[0]


def _by_text(r, text):
    return [e for e in r.elements.elements if normalize(e.text) == normalize(text)]


def _diffs(r, field):
    return [d for d in r.diff.diffs if d.field == field]


def _item(r, field, item):
    hits = [d for d in _diffs(r, field) if d.item == item]
    assert hits, f"no diff for {field}/{item}"
    return hits


def test_ingredients(r):
    il = _one(r, "ingredients").ingredients
    assert len(il.items) == 16
    by = {i.name: i for i in il.items}
    assert by["Organic Wholegrain Oat Flakes"].percent == 79
    assert by["Honey"].percent == 1
    oil = by["Vegetable Oil"]
    assert [s.name for s in oil.sub_items] == ["Rapeseed", "Sunflower"]
    assert oil.qualifier == "in varying proportions"
    assert [s.name for s in by["Crystallized Ginger"].sub_items] == ["cane sugar"]
    assert il.items[-1].name == "Natural Flavoring"


def test_allergen_statement(r):
    a = _one(r, "allergen").allergens
    assert a.contains == []
    assert {"Almonds", "Pecan Nuts", "Walnuts"} <= set(a.may_contain)


def test_us_panel_rows(r):
    e = _one(r, "nutrition_panel_us")
    t = e.nutrition
    assert e.panel_name == "Left panel" and e.visible
    assert len(t.rows) == 15 and not t.unparsed
    assert t.servings_per_container == 8
    assert t.serving_size_amount == 85 and t.serving_size_unit is None
    assert "SERVING_SIZE_UNIT_MISSING" in {w.code for w in r.elements.warnings}
    for key, amount, unit, pct in [
        ("energy_kcal", 166, "kcal", None),
        ("total_fat", 15, "g", 2.2),
        ("saturated_fat", 5, "g", 8),
        ("trans_fat", 8, "g", None),
        ("sodium", 23, "mg", 12),
        ("total_carbohydrate", 66, "g", 18),
        ("total_sugars", 18, "g", None),
        ("added_sugars", 0, "g", 0),
        ("protein", 34, "g", None),
        ("potassium", 23, "mg", 11),
    ]:
        row = t.row(key)
        assert (row.amount, row.unit, row.percent) == (amount, unit, pct), key
    assert t.row("energy_kcal").unit_implied
    assert t.row("added_sugars").parent == "total_sugars"


def test_hidden_eu_table(r):
    e = _one(r, "nutrition_table_eu")
    t = e.nutrition
    assert not e.visible and t.hidden and t.format == "eu" and t.basis == "per 100g"
    assert len(t.rows) == 9
    assert (t.row("energy_kj").amount, t.row("energy_kcal").amount) == (1868, 445)
    assert t.row("saturated_fat").parent == "total_fat"
    assert (t.row("salt").amount, t.row("salt").unit) == (0.04, "g")


def test_eu_strip(r):
    e = _one(r, "nutrition_strip_eu")
    t = e.nutrition
    assert e.panel_name == "Back panel" and len(t.rows) == 6
    assert (t.row("energy_kj").amount, t.row("energy_kcal").amount) == (197, 46)
    assert (t.row("salt").amount, t.row("salt").percent) == (0.4, 10)


def test_net_qty_and_other_fields(r):
    net = _one(r, "net_qty")
    assert net.panel_name == "Back panel"
    assert [(q.value, q.unit) for q in net.quantities] == [(480, "g")]
    assert _one(r, "marketing_copy").spec_key == "marketing_copy"
    assert _one(r, "manufacturer").text.startswith("PRODUCED BY")
    assert _one(r, "storage").spec_key == "storage"


def test_badges_keep_text_box_and_expose_union(r):
    badges = r.elements.of_kind("claim_badge")
    assert sorted(normalize(e.text) for e in badges) == ["gmo free", "no added sugar", "oven baked"]
    for e in badges:
        assert e.background_graphic_id is not None
        assert iou(e.bbox, e.union_bbox) < 1.0
        assert e.union_bbox[0] <= e.bbox[0] and e.union_bbox[2] >= e.bbox[2]


def test_copies_are_merged_into_one_element(r):
    pack = _by_text(r, "PACKAGING POWERED BY")
    assert len(pack) == 1
    assert sum(c.role == "copy" for c in pack[0].copies) == 1
    front = [e for e in _by_text(r, "PACKED WITH GOODNESS") if e.panel_name == "Front panel"]
    assert len(front) == 1 and front[0].visibility == "covered_by_outline_copy"
    assert sum(c.role == "copy" for c in front[0].copies) == 3


def test_photos_are_clipped(r):
    for e in r.elements.of_kind("photo"):
        w, h = e.bbox[2] - e.bbox[0], e.bbox[3] - e.bbox[1]
        assert w < 600 and h < 600, e.id  # the unclipped placements are up to 962 pt wide


def test_spec_diff_totals(r):
    assert (len(r.diff.diffs), len(r.diff.matches)) == (17, 25)


def test_spec_diff_ingredients(r):
    honey = _item(r, "ingredients", "Honey")[0]
    assert honey.kind == "DIFF" and "9% vs 1%" in honey.detail
    blue = _item(r, "ingredients", "Dried Blueberries")[0]
    assert blue.kind == "AMBIGUOUS" and "Dried Strawberries" in blue.detail
    sunflower = _item(r, "ingredients", "Sunflower Seeds")
    assert any("listed twice in the content sheet" in d.detail for d in sunflower)
    assert any("order differs" in d.detail for d in sunflower)
    only_artwork = {d.item for d in _diffs(r, "ingredients") if d.kind == "NOT_IN_SPEC"}
    assert only_artwork == {"Walnuts", "Flax Seeds", "Dried Strawberries", "Pumpkin Seeds"}


def test_spec_diff_other_fields(r):
    assert _diffs(r, "dietary")[0].kind == "DIFF"
    nutrition = {d.item: d for d in _diffs(r, "nutrition")}
    assert nutrition["Sodium"].spec_value.startswith("25mg") and "23mg" in nutrition["Sodium"].artwork_value
    assert nutrition["Total Carbohydrate"].spec_value.startswith("15g")
    assert nutrition["Total Carbohydrate"].artwork_value.startswith("66g")
    assert set(nutrition) == {"Sodium", "Total Carbohydrate"}
    assert _diffs(r, "manufacturer")[0].kind == "NOT_IN_SPEC"
    assert _diffs(r, "serving_size")[0].kind == "AMBIGUOUS"
    assert {d.item for d in _diffs(r, "claims")} == {
        "USDA Organic",
        "Certified Vegan (vegan.org)",
        "How2Recycle / recyclable paperboard mark",
    }
    for field in ("allergen_statement", "storage", "marketing_copy", "net_quantity", "upc", "legal_name"):
        assert field in r.diff.matches, field


def test_spec_reading(r):
    assert r.spec.get("upc").value == "1 20000 00003 6"
    assert r.spec.get("nutritive_sweetener").value == "Honey, Coconut Sugar"
    sodium = next(n for n in r.spec.nutrients if n.canonical == "sodium")
    assert sodium.amount == 25 and sodium.basis_status == "AMBIGUOUS" and sodium.formulas
