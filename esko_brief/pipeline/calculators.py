"""All arithmetic lives here (CLAUDE.md rule 1). A missing or unusable input gives None, never a guess."""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

from esko_brief.rules_loader import load_rules

GRAMS_PER_OZ = 28.349523125  # exact (international avoirdupois ounce)
_TO_GRAMS = {"g": 1.0, "kg": 1000.0, "mg": 0.001, "mcg": 0.000001, "µg": 0.000001, "oz": GRAMS_PER_OZ}
_TO_GRAMS.update({"lb": 16 * GRAMS_PER_OZ, "lbs": 16 * GRAMS_PER_OZ})


def to_grams(value: float | None, unit: str | None) -> float | None:
    """Mass units only; volumes ("ml", "fl oz", "cup") cannot be converted without a density."""
    factor = _TO_GRAMS.get((unit or "").lower())
    return None if value is None or factor is None else value * factor


def g_to_oz(grams: float | None) -> float | None:
    return None if grams is None else grams / GRAMS_PER_OZ


def oz_to_g(oz: float | None) -> float | None:
    return None if oz is None else oz * GRAMS_PER_OZ


def lb_oz(total_oz: float) -> tuple[int, float]:
    """Whole pounds and remaining ounces of an ounce figure already rounded to two decimals."""
    pounds = int(total_oz // 16)
    return pounds, round_half_up(total_oz - 16 * pounds, 2)


def net_wt_statement(grams: float, given: str, metric: bool) -> str | None:
    """US net quantity statement (21 CFR 101.7, unverified). `given` is the quantity as the email wrote it.

    From 1 lb up to (not including) 4 lb: ounces, then pounds and remaining ounces in parentheses, then metric.
    4 lb and over is not implemented: None.
    """
    total = round_half_up(g_to_oz(grams), 2)
    if total >= 64:
        return None
    if total >= 16:
        pounds, rest = lb_oz(total)
        remainder = f" {rest:.2f}".removesuffix(".00") + " OZ" if rest else ""
        ounces = f"{total:.2f}" if metric else f"{total:.2f}".removesuffix(".00")
        other = given if metric else f"{round_pct(grams)} g"
        return f"NET WT {ounces} OZ ({pounds} LB{remainder}) {other}"
    if metric:
        return f"NET WT {g_to_oz(grams):.2f} OZ ({given})"
    return f"NET WT {given.upper()} ({round_pct(grams)} g)"


def round_half_up(value: float, places: int = 0) -> float:
    return float(Decimal(str(value)).quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP))


def round_pct(value: float) -> int:
    return int(round_half_up(value))


def servings(net_g: float | None, serving_g: float | None) -> float | None:
    if net_g is None or not serving_g:
        return None
    return net_g / serving_g


def percent_dv(nutrient: str | None, amount: float | None, unit: str | None) -> float | None:
    """Unrounded percent of the Daily Value (rules/daily_values.yaml)."""
    dv = load_rules("daily_values.yaml")["daily_values"].get(nutrient)
    if dv is None:
        return None
    have, ref = to_grams(amount, unit), to_grams(dv["value"], dv["unit"])
    return None if have is None or not ref else 100 * have / ref


def atwater_kcal(fat_g: float | None, carb_g: float | None, protein_g: float | None) -> float | None:
    """General 9 / 4 / 4 factors."""
    if fat_g is None or carb_g is None or protein_g is None:
        return None
    return 9 * fat_g + 4 * carb_g + 4 * protein_g


def relative_difference_pct(value: float | None, reference: float | None) -> float | None:
    if value is None or not reference:
        return None
    return 100 * abs(value - reference) / abs(reference)
