"""Nutrition tables parsed from LINE POSITIONS, not blocks.

Blocks split a Nutrition Facts panel into a label column and a %DV column, so rows are rebuilt geometrically:
lines whose vertical centres are within half a line height form one row, read left to right. Each row is then
matched against a small grammar (servings, serving size, calories, "Energy XkJ/Ykcal", "Incl. Xg Added Sugars",
"of which ...", and generic "Label amount unit ... NN%"). Unmatched rows are kept in `unparsed`.
All numbers are read from the printed text.
"""

from __future__ import annotations

import re
from functools import cache

import pymupdf

from esko_brief.model.elements import NutritionRow, NutritionTable
from esko_brief.model.pack_model import TextLine
from esko_brief.rules_loader import load_rules

NUM = r"(\d+(?:[.,]\d+)?)"
UNIT = r"(mcg|µg|mg|g|kcal|kj|iu)"


@cache
def _nutrient_patterns() -> list[tuple[str, re.Pattern]]:
    cfg = load_rules("nutrients.yaml")
    return [(n["key"], re.compile(p, re.I)) for n in cfg["nutrients"] for p in n["patterns"]]


def canonical_nutrient(label: str) -> str | None:
    clean = re.sub(r"^(of which|incl\.?|includes?)\s+", "", label.strip(), flags=re.I)
    clean = re.sub(r"\s+", " ", clean).strip(" :*")
    for key, pat in _nutrient_patterns():
        if pat.search(clean):
            return key
    return None


def _f(text: str | None) -> float | None:
    return None if text is None else float(text.replace(",", "."))


def group_rows(lines: list[TextLine]) -> list[list[TextLine]]:
    rows: list[list[TextLine]] = []
    for ln in sorted(lines, key=lambda ln: ((ln.bbox[1] + ln.bbox[3]) / 2, ln.bbox[0])):
        cy, h = (ln.bbox[1] + ln.bbox[3]) / 2, ln.bbox[3] - ln.bbox[1]
        if rows:
            last = rows[-1]
            lcy = sum((x.bbox[1] + x.bbox[3]) / 2 for x in last) / len(last)
            lh = min(x.bbox[3] - x.bbox[1] for x in last)
            if abs(cy - lcy) <= 0.5 * min(h, lh):
                last.append(ln)
                continue
        rows.append([ln])
    return [sorted(r, key=lambda ln: ln.bbox[0]) for r in rows]


def _bbox(row: list[TextLine]):
    r = pymupdf.Rect()
    for ln in row:
        r.include_rect(ln.bbox)
    return tuple(round(v, 2) for v in r)


def parse_nutrition(lines: list[TextLine], hidden: bool = False) -> tuple[NutritionTable, list[str]]:
    """(table, warnings)."""
    table = NutritionTable(format="unknown", hidden=hidden)
    warnings: list[str] = []
    last_parent: str | None = None
    footnote: list[str] = []
    for row in group_rows(lines):
        text = re.sub(r"\s+", " ", " ".join(ln.text for ln in row)).strip()
        low = text.lower()
        ids, box = [ln.id for ln in row], _bbox(row)

        def add(
            nutrient,
            label,
            amount=None,
            unit=None,
            percent=None,
            parent=None,
            implied=False,
            amount_text=None,
            ids=ids,
            box=box,
        ):
            table.rows.append(
                NutritionRow(
                    nutrient=nutrient,
                    label=label,
                    amount=_f(amount),
                    amount_text=amount_text or amount,
                    unit=unit,
                    unit_implied=implied,
                    percent=_f(percent),
                    parent=parent,
                    line_ids=ids,
                    bbox=box,
                )
            )

        if footnote or low.startswith("*"):
            footnote.append(text)
            continue
        if low in ("nutrition facts", "nutrition information"):
            table.title = text
            continue
        if low.startswith("% daily value") or low == "amount per serving":
            table.format = "us_fda"
            table.basis = table.basis or "per serving"
            continue
        m = re.match(r"^typical values? per (\d+\s?(?:g|ml))", low)
        if m:
            table.format, table.basis = "eu", f"per {m.group(1)}"
            continue
        m = re.match(rf"^{NUM}\s+servings? per (container|package|pack)", low)
        if m:
            table.servings_per_container = _f(m.group(1))
            table.format = "us_fda"
            continue
        m = re.match(r"^serving size\s*(.*)$", text, re.I)
        if m:
            table.serving_size_text = m.group(1).strip() or None
            sm = re.match(rf"^{NUM}\s*([a-zA-Z]+)?", m.group(1).strip())
            if sm:
                table.serving_size_amount = _f(sm.group(1))
                table.serving_size_unit = sm.group(2)
            if table.serving_size_text and not table.serving_size_unit:
                warnings.append(
                    f"SERVING_SIZE_UNIT_MISSING: serving size '{table.serving_size_text}' has no unit"
                )
            continue
        m = re.match(rf"^(calories|energy)\s+{NUM}\s*kj\s*/?\s*{NUM}\s*kcal(?:\s+{NUM}\s*%)?$", low)
        if m:
            add("energy_kj", text.split()[0], m.group(2), "kJ", m.group(4))
            add("energy_kcal", text.split()[0], m.group(3), "kcal", m.group(4))
            last_parent = None
            continue
        m = re.match(rf"^calories\s+{NUM}$", low)
        if m:
            add("energy_kcal", "Calories", m.group(1), "kcal", implied=True)
            continue
        m = re.match(rf"^(incl(?:udes|\.)?)\s+{NUM}\s*{UNIT}\s+added sugars?(?:\s+{NUM}\s*%)?$", low)
        if m:
            add("added_sugars", text, m.group(2), m.group(3), m.group(4), parent="total_sugars")
            continue
        m = re.match(
            rf"^(?P<label>[a-z][a-z .,'()-]*?)\s+(?P<amt><?\s*{NUM})\s*(?P<unit>{UNIT})\b(?:.*?{NUM}\s*%)?\s*\*?$",
            low,
        )
        if m:
            label = text[: len(m.group("label"))].strip()
            nutrient = canonical_nutrient(label)
            parent = last_parent if low.startswith("of which") else None
            amount = re.sub(r"[<\s]", "", m.group("amt"))
            pct = m.group(m.re.groups) if m.lastindex and m.group(m.re.groups) else None
            unit = m.group("unit")
            unit = {"kj": "kJ", "µg": "mcg"}.get(unit, unit)
            add(nutrient, label, amount, unit, pct, parent=parent, amount_text=m.group("amt").strip())
            if nutrient is None:
                warnings.append(f"NUTRIENT_UNKNOWN: label '{label}' is not in rules/nutrients.yaml")
            if parent is None:
                last_parent = nutrient
            continue
        table.unparsed.append(text)
    table.footnote = " ".join(footnote) or None
    if table.format == "unknown" and any(r.unit == "kJ" for r in table.rows):
        table.format = "eu"
    for u in table.unparsed:
        warnings.append(f"NUTRITION_ROW_UNPARSED: '{u}'")
    return table, warnings


def parse_strip_item(text: str) -> list[NutritionRow]:
    """One EU-style front/back strip item: 'Fat 3.8g 4%', 'Calories 197kJ 46kcal 4%'."""
    flat = re.sub(r"\s+", " ", text).strip()
    low = flat.lower()
    m = re.match(rf"^(calories|energy)\s+{NUM}\s*kj\s*/?\s*{NUM}\s*kcal(?:\s+{NUM}\s*%)?$", low)
    if m:
        label = flat.split()[0]
        return [
            NutritionRow(
                nutrient="energy_kj",
                label=label,
                amount=_f(m.group(2)),
                amount_text=m.group(2),
                unit="kJ",
                percent=_f(m.group(4)),
            ),
            NutritionRow(
                nutrient="energy_kcal",
                label=label,
                amount=_f(m.group(3)),
                amount_text=m.group(3),
                unit="kcal",
                percent=_f(m.group(4)),
            ),
        ]
    m = re.match(
        rf"^(?P<label>[a-z][a-z .'-]*?)\s+(?P<amt>{NUM})\s*(?P<unit>{UNIT})(?:\s+(?P<pct>{NUM})\s*%)?$", low
    )
    if m:
        label = flat[: len(m.group("label"))]
        return [
            NutritionRow(
                nutrient=canonical_nutrient(label),
                label=label,
                amount=_f(m.group("amt")),
                amount_text=m.group("amt"),
                unit=m.group("unit"),
                percent=_f(m.group("pct")),
            )
        ]
    return []
