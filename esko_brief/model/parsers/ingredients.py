"""Ingredient list -> ordered items with percentages, sub-items and qualifiers.

"INGREDIENTS: Oat Flakes (79%), Vegetable Oil (Rapeseed and Sunflower in varying proportions), Cane Sugar 1%."
  1 Oat Flakes            percent 79
  2 Vegetable Oil         sub-items [Rapeseed, Sunflower], qualifier "in varying proportions"
  3 Cane Sugar            percent 1

Items are split on commas at parenthesis depth 0. A full stop at depth 0 followed by a capitalised word also
separates items ("... Pink Salt. Natural Flavoring."), with a warning, because it is ambiguous on a label.
Percentages are read from the text; nothing is computed.
"""

from __future__ import annotations

import re

from esko_brief.model.elements import Ingredient, IngredientList
from esko_brief.text_norm import join_lines, normalize

PREFIX = re.compile(r"^\s*(ingredients?)\s*:\s*", re.I)
PERCENT = re.compile(r"^\s*(\d+(?:[.,]\d+)?)\s*%\s*$")
TRAILING_PERCENT = re.compile(r"\s+(\d+(?:[.,]\d+)?)\s*%\s*$")
QUALIFIER = re.compile(r"\b(in (?:varying|variable|different) (?:proportions|amounts|quantities))\b", re.I)
OPEN, CLOSE = "([", ")]"


def _split_top_level(text: str) -> tuple[list[str], bool]:
    """Split on commas (and sentence full stops) outside parentheses. Returns (parts, period_split_used)."""
    parts, buf, depth, period_split = [], [], 0, False
    i = 0
    while i < len(text):
        ch = text[i]
        if ch in OPEN:
            depth += 1
        elif ch in CLOSE:
            depth = max(0, depth - 1)
        if depth == 0 and ch == ",":
            parts.append("".join(buf))
            buf = []
        elif (
            depth == 0
            and ch == "."
            and re.match(r"\.\s+[A-Z]", text[i:])
            and not re.search(r"\d$", "".join(buf))
        ):
            parts.append("".join(buf))
            buf = []
            period_split = True
        else:
            buf.append(ch)
        i += 1
    parts.append("".join(buf))
    return parts, period_split


def _parentheticals(raw: str) -> tuple[str, list[str]]:
    """('name outside parentheses', ['content of each top-level parenthetical'])."""
    name, groups, buf, depth = [], [], [], 0
    for ch in raw:
        if ch in OPEN:
            if depth > 0:
                buf.append(ch)
            depth += 1
        elif ch in CLOSE and depth > 0:
            depth -= 1
            if depth == 0:
                groups.append("".join(buf))
                buf = []
            else:
                buf.append(ch)
        elif depth > 0:
            buf.append(ch)
        else:
            name.append(ch)
    if buf:  # unbalanced: keep the text
        groups.append("".join(buf))
    return re.sub(r"\s+", " ", "".join(name)).strip(), groups


def _number(text: str) -> float:
    return float(text.replace(",", "."))


def parse_item(raw: str, pos: int) -> Ingredient:
    raw = raw.strip().rstrip(".").strip()
    name, groups = _parentheticals(raw)
    item = Ingredient(pos=pos, name=name, raw=raw)
    m = TRAILING_PERCENT.search(name)
    if m:
        item.percent, item.percent_text = _number(m.group(1)), m.group(1) + "%"
        item.name = name[: m.start()].strip()
    for g in groups:
        pm = PERCENT.match(g)
        if pm:
            item.percent, item.percent_text = _number(pm.group(1)), pm.group(1) + "%"
            continue
        q = QUALIFIER.search(g)
        if q:
            item.qualifier = q.group(1)
            g = (g[: q.start()] + g[q.end() :]).strip()
        if not g:
            continue
        subs, _ = _split_top_level(g)
        pieces = [p for s in subs for p in re.split(r"\s+(?:and|or|&)\s+", s) if p.strip()]
        item.sub_items.extend(parse_item(p, k) for k, p in enumerate(pieces, start=1))
    return item


def parse_ingredients(text: str) -> IngredientList:
    flat = re.sub(r"\s+", " ", join_lines(text)).strip()
    prefix = None
    m = PREFIX.match(flat)
    if m:
        prefix, flat = m.group(1), flat[m.end() :]
    parts, period_split = _split_top_level(flat)
    out = IngredientList(prefix=prefix, items=[])
    if period_split:
        out.warnings.append("INGREDIENT_PERIOD_SEPARATOR: a full stop separates items; treated as a comma")
    seen: dict[str, int] = {}
    for k, raw in enumerate(parts):
        if not raw.strip(" ."):
            if k < len(parts) - 1:  # a trailing empty part is just the end of the list
                out.warnings.append("EMPTY_INGREDIENT: empty item between separators")
            continue
        item = parse_item(raw, len(out.items) + 1)
        key = normalize(item.name)
        if key in seen:
            out.warnings.append(
                f"DUPLICATE_INGREDIENT: '{item.name}' appears at positions {seen[key]} and {item.pos}"
            )
        seen.setdefault(key, item.pos)
        out.items.append(item)
    return out
