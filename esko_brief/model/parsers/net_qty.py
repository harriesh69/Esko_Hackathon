"""Quantities in text: '250g', 'NET WT 8.8 OZ (250 g)' -> [{value, unit, system}]. Values are read, not computed."""

from __future__ import annotations

import re

from esko_brief.model.elements import Quantity

UNITS = {
    "g": "metric",
    "kg": "metric",
    "mg": "metric",
    "ml": "metric",
    "l": "metric",
    "oz": "us",
    "lb": "us",
    "lbs": "us",
    "fl oz": "us",
}
QTY = re.compile(r"(\d+(?:[.,]\d+)?)\s*(fl\.?\s*oz|kg|mg|ml|lbs|lb|oz|g|l)\b", re.I)


def parse_quantities(text: str) -> list[Quantity]:
    out = []
    for m in QTY.finditer(text):
        unit = re.sub(r"\.?\s+", " ", m.group(2).lower()).replace("fl.", "fl")
        unit = "fl oz" if unit.startswith("fl") else unit
        out.append(
            Quantity(value=float(m.group(1).replace(",", ".")), unit=unit, system=UNITS[unit], raw=m.group(0))
        )
    return out
