"""Allergen statement -> 'contains' and 'may contain' lists (text only, no allergen knowledge here)."""

from __future__ import annotations

import re

from esko_brief.model.elements import AllergenInfo
from esko_brief.text_norm import join_lines

PREFIX = re.compile(r"^\s*allergens?( information| advice)?\s*:\s*", re.I)


def parse_allergens(text: str) -> AllergenInfo:
    flat = re.sub(r"\s+", " ", join_lines(text)).strip()
    body = PREFIX.sub("", flat)
    info = AllergenInfo(raw=flat)
    mode = None
    for frag in re.split(r"[,;.]\s*", body):
        frag = frag.strip()
        if not frag:
            continue
        m = re.match(r"^(may contain|contains?)\s*:?\s*(.*)$", frag, re.I)
        if m:
            mode = "may" if m.group(1).lower().startswith("may") else "contains"
            frag = m.group(2)
        target = info.may_contain if mode == "may" else info.contains
        target.extend(p.strip() for p in re.split(r"\s+(?:or|and)\s+", frag) if p.strip())
    return info
