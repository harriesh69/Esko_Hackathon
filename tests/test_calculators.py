import pytest

from esko_brief.pipeline import calculators as c


def test_mass_conversions():
    assert c.g_to_oz(28.349523125) == pytest.approx(1)
    assert c.oz_to_g(c.g_to_oz(250)) == pytest.approx(250)
    assert c.to_grams(2, "kg") == 2000
    assert c.to_grams(500, "mg") == 0.5
    assert c.to_grams(1, "lb") == pytest.approx(453.59237)


@pytest.mark.parametrize("unit", ["ml", "cup", "fl oz", None])
def test_non_mass_units_are_not_converted(unit):
    assert c.to_grams(1, unit) is None


def test_rounding_is_half_up():
    assert (c.round_pct(2.5), c.round_pct(3.5), c.round_pct(2.4)) == (3, 4, 2)
    assert c.round_half_up(1.005, 2) == 1.01


def test_percent_dv():
    assert c.percent_dv("total_fat", 39, "g") == pytest.approx(50)
    assert c.percent_dv("sodium", 1.15, "g") == pytest.approx(50)  # unit converted to the DV unit
    assert c.percent_dv("unknown", 1, "g") is None
    assert c.percent_dv("sodium", None, "mg") is None


def test_servings_and_atwater():
    assert c.servings(500, 50) == 10
    assert c.atwater_kcal(10, 20, 5) == 190
    assert c.relative_difference_pct(150, 100) == 50


@pytest.mark.parametrize(
    ("grams", "text"),
    [
        (600, "NET WT 21.16 OZ (1 LB 5.16 OZ) 600 g"),
        (480, "NET WT 16.93 OZ (1 LB 0.93 OZ) 480 g"),
        (300, "NET WT 10.58 OZ (300 g)"),
    ],
)
def test_net_weight_statement(grams, text):
    assert c.net_wt_statement(grams, f"{grams} g", True) == text


def test_net_weight_statement_from_us_units():
    assert c.net_wt_statement(c.oz_to_g(20), "20 oz", False) == "NET WT 20 OZ (1 LB 4 OZ) 567 g"
    assert c.net_wt_statement(c.to_grams(2, "lb"), "2 lb", False) == "NET WT 32 OZ (2 LB) 907 g"


def test_no_net_weight_statement_from_4_lb():
    assert c.net_wt_statement(1814, "1814 g", True).startswith("NET WT 63.99 OZ (3 LB 15.99 OZ)")
    assert c.net_wt_statement(c.to_grams(4, "lb"), "4 lb", False) is None
    assert c.net_wt_statement(2000, "2 kg", True) is None


def test_missing_input_gives_none():
    assert c.g_to_oz(None) is None and c.oz_to_g(None) is None
    assert c.servings(500, 0) is None and c.servings(None, 50) is None
    assert c.atwater_kcal(1, None, 1) is None
    assert c.relative_difference_pct(None, 1) is None
