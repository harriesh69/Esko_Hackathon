"""Where a row's box goes, for the UI render and the PDF export alike.

The row's current value is looked for, word by word, among the words inside the element. Whole words of the element only:
a substring search would find "8" inside "85" and "18%". Found once: the box is that text. Not found, or
found in several places: the box stays the whole element.
"""

from __future__ import annotations

import pymupdf

from esko_brief.model.elements import LogicalElement
from esko_brief.pipeline.impact_engine import BriefRow
from esko_brief.text_norm import normalize


def _squash(text: str) -> str:
    return "".join(normalize(text).split())


def own_words(page: pymupdf.Page, element: LogicalElement) -> list[tuple[str, pymupdf.Rect]]:
    """The words of the element itself. Other text can lie in the same place (hidden content, dieline
    labels), so a word counts only if its whole PDF line is part of the element's text."""
    area, own = pymupdf.Rect(element.union_bbox), _squash(element.text)
    lines: dict[tuple, list] = {}
    for x0, y0, x1, y1, text, block, line, _ in page.get_text("words"):
        lines.setdefault((block, line), []).append((text, pymupdf.Rect(x0, y0, x1, y1)))
    out = []
    for found in lines.values():
        if _squash(" ".join(text for text, _ in found)) in own:
            out += [(normalize(t), b) for t, b in found if area.contains((b.tl + b.br) / 2) and normalize(t)]
    return out


def value_box(page: pymupdf.Page, element: LogicalElement, value: str) -> tuple | None:
    wanted = [w for w in (normalize(t) for t in value.split()) if w]
    if not wanted:
        return None
    inside = own_words(page, element)
    found: list[pymupdf.Rect] = []
    for start in range(len(inside) - len(wanted) + 1):
        run = inside[start : start + len(wanted)]
        if [text for text, _ in run] != wanted:
            continue
        union = pymupdf.Rect(run[0][1])
        for _, box in run[1:]:
            union |= box
        # stroke and fill copies of the same text overlap: they are one place
        if not any(union.intersects(other) for other in found):
            found.append(union)
    return tuple(found[0]) if len(found) == 1 else None


def targets(
    rows: list[BriefRow], elements: list[LogicalElement], page: pymupdf.Page | None = None
) -> list[tuple[BriefRow, LogicalElement, tuple, bool]]:
    """(row, element, box, narrowed) for every element of every row that is not rejected."""
    by_id = {e.id: e for e in elements}
    out = []
    for row in rows:
        if row.status == "REJECTED":
            continue
        for element in (by_id[i] for i in row.element_ids if i in by_id):
            narrow = value_box(page, element, row.current) if page is not None else None
            out.append((row, element, narrow or element.union_bbox, narrow is not None))
    return out
