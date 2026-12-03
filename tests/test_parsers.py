"""Ingredient, allergen, quantity and nutrition parsers (synthetic text; numbers only read, never computed)."""

import pytest

from esko_brief.model.pack_model import TextLine
from esko_brief.model.parsers.allergens import parse_allergens
from esko_brief.model.parsers.ingredients import parse_ingredients
from esko_brief.model.parsers.net_qty import parse_quantities
from esko_brief.model.parsers.nutrition import canonical_nutrient, parse_nutrition, parse_strip_item


def test_ingredients_percent_subitems_qualifier():
    il = parse_ingredients(
        "INGREDIENTS: Oat Flakes (79%), Vegetable Oil (Rapeseed and Sunflower in varying proportions),\n"
        "Honey 1%, Ginger (cane sugar), Salt."
    )
    assert il.prefix == "INGREDIENTS"
    names = [i.name for i in il.items]
    assert names == ["Oat Flakes", "Vegetable Oil", "Honey", "Ginger", "Salt"]
    oat, oil, honey, ginger, _ = il.items
    assert oat.percent == 79 and oat.percent_text == "79%"
    assert [s.name for s in oil.sub_items] == ["Rapeseed", "Sunflower"]
    assert oil.qualifier == "in varying proportions" and oil.percent is None
    assert honey.percent == 1
    assert [s.name for s in ginger.sub_items] == ["cane sugar"]


def test_ingredients_nested_parentheses_and_line_hyphen():
    il = parse_ingredients("Chocolate (sugar, cocoa butter (12%), milk), Crys-\ntallized Ginger")
    choc = il.items[0]
    assert [s.name for s in choc.sub_items] == ["sugar", "cocoa butter", "milk"]
    assert choc.sub_items[1].percent == 12
    assert il.items[1].name == "Crystallized Ginger"


def test_ingredients_period_separator_empty_and_duplicate():
    il = parse_ingredients("Salt, , Sugar, Salt. Natural Flavouring.")
    assert [i.name for i in il.items] == ["Salt", "Sugar", "Salt", "Natural Flavouring"]
    codes = {w.split(":")[0] for w in il.warnings}
    assert codes == {"INGREDIENT_PERIOD_SEPARATOR", "EMPTY_INGREDIENT", "DUPLICATE_INGREDIENT"}


def test_decimal_percent_is_not_a_separator():
    il = parse_ingredients("Sugar 1.5%, Salt")
    assert il.items[0].percent == 1.5 and len(il.items) == 2


def test_allergens():
    a = parse_allergens("ALLERGEN INFORMATION: Contains Milk, Soy. May Contain Walnuts or Peanuts, Oats.")
    assert a.contains == ["Milk", "Soy"]
    assert a.may_contain == ["Walnuts", "Peanuts", "Oats"]


@pytest.mark.parametrize(
    "text,expected",
    [
        ("480g", [(480.0, "g", "metric")]),
        ("NET WT 16.9 OZ (480 g)", [(16.9, "oz", "us"), (480.0, "g", "metric")]),
        ("12 fl. oz (355 ml)", [(12.0, "fl oz", "us"), (355.0, "ml", "metric")]),
    ],
)
def test_quantities(text, expected):
    assert [(q.value, q.unit, q.system) for q in parse_quantities(text)] == expected


def _line(i, text, x, y, h=8):
    return TextLine(
        id=f"l{i}",
        text=text,
        raw_text=text,
        span_ids=[],
        bbox=(x, y, x + 5 * len(text), y + h),
        font_size=h,
        color=(0,),
    )


def test_us_panel_rows_from_line_positions():
    lines = [
        _line(1, "Nutrition Facts", 0, 0, 16),
        _line(2, "4 servings per container", 0, 20),
        _line(3, "Serving size", 0, 30),
        _line(4, "1 cup (30g)", 100, 30),  # same row, far right
        _line(5, "Calories", 0, 45, 16),
        _line(6, "120", 100, 44, 18),
        _line(7, "% Daily Value*", 80, 64),
        _line(8, "Total Fat 2g", 0, 74),
        _line(9, "3%", 120, 74),
        _line(10, "Incl. 5g Added Sugars", 0, 84),
        _line(11, "10%", 120, 84),
        _line(12, "Vitamin D 2mcg", 0, 94),
        _line(13, "10%", 120, 94),
        _line(14, "* The % Daily Value tells you", 0, 110),
        _line(15, "how much a nutrient adds.", 0, 118),
    ]
    t, warns = parse_nutrition(lines)
    assert t.format == "us_fda" and t.basis == "per serving" and t.title == "Nutrition Facts"
    assert t.servings_per_container == 4
    assert (t.serving_size_amount, t.serving_size_unit) == (1, "cup")
    by = {r.nutrient: r for r in t.rows}
    assert by["energy_kcal"].amount == 120 and by["energy_kcal"].unit_implied
    assert (by["total_fat"].amount, by["total_fat"].unit, by["total_fat"].percent) == (2, "g", 3)
    assert by["added_sugars"].amount == 5 and by["added_sugars"].percent == 10
    assert by["vitamin_d"].unit == "mcg"
    assert t.footnote.startswith("* The % Daily Value") and not t.unparsed and not warns


def test_eu_table_energy_and_of_which():
    lines = [
        _line(1, "Typical Values per 100g", 0, 0),
        _line(2, "Energy 1868kJ/445kcal", 0, 10),
        _line(3, "Fat 15g", 0, 20),
        _line(4, "of which saturates 2.2g", 0, 30),
        _line(5, "Mystery Thing 3g", 0, 40),
    ]
    t, warns = parse_nutrition(lines, hidden=True)
    assert t.format == "eu" and t.basis == "per 100g" and t.hidden
    by = {r.label: r for r in t.rows}
    assert [r.nutrient for r in t.rows if r.label == "Energy"] == ["energy_kj", "energy_kcal"]
    assert by["of which saturates"].parent == "total_fat"
    assert by["Mystery Thing"].nutrient is None
    assert any(w.startswith("NUTRIENT_UNKNOWN") for w in warns)


def test_serving_size_without_unit_warns():
    t, warns = parse_nutrition([_line(1, "Serving size", 0, 0), _line(2, "85", 100, 0)])
    assert t.serving_size_amount == 85 and t.serving_size_unit is None
    assert any(w.startswith("SERVING_SIZE_UNIT_MISSING") for w in warns)


def test_strip_items_and_canonical_names():
    rows = parse_strip_item("Calories 197kJ 46kcal 4%")
    assert [(r.nutrient, r.amount, r.unit, r.percent) for r in rows] == [
        ("energy_kj", 197, "kJ", 4),
        ("energy_kcal", 46, "kcal", 4),
    ]
    assert parse_strip_item("Saturates 1.1g 6%")[0].nutrient == "saturated_fat"
    assert parse_strip_item("no numbers here") == []
    assert canonical_nutrient("of which sugars") == "total_sugars"
    assert canonical_nutrient("Sat. Fat") == "saturated_fat"
