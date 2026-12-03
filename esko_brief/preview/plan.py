"""Brief rows -> what the 'after' mock-up draws, element by element.

Only values the brief states are drawn. A value that is still open is a hatched placeholder; a model guess,
or anything inside a nutrition table, is outlined and labelled, never typeset; an ingredient change re-flows
the whole ingredient paragraph, so neighbouring words are never covered.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

from esko_brief.export.boxes import own_words
from esko_brief.model.elements import LogicalElement
from esko_brief.pipeline.impact_engine import BriefRow

Mode = Literal["replace", "remove", "placeholder", "mark"]
NUTRITION_KINDS = ("nutrition_panel_us", "nutrition_strip_eu", "nutrition_table_eu")
BADGE_KINDS = ("claim_badge", "mark", "logo")
REMOVE = "(remove)"


class Edit(BaseModel):
    rows: list[int]
    element_id: str
    kind: str
    mode: Mode
    bbox: tuple[float, float, float, float]
    text: str = ""
    label: str = ""
    note: str = ""
    words: list[tuple[float, float, float, float]] = []  # the element's own words, the only text removed
    panel: tuple[float, float, float, float] | None = None  # room to spill into when the text does not fit
    on_pdp: bool = False


class NotDrawn(BaseModel):
    row: int
    element: str
    why: str


def is_open(value: str) -> bool:
    v = value.strip()
    return v == "" or v.startswith("TBD") or v.startswith("Placeholder") or "designer to confirm" in v


def _flat(text: str) -> str:
    return " ".join(text.split())


def _remove_item(text: str, raw: str) -> str:
    for pattern in (f", {raw}", f"{raw}, ", raw):
        if pattern in text:
            return text.replace(pattern, "", 1)
    return text


def ingredient_paragraph(element: LogicalElement, rows: list[BriefRow]) -> tuple[str, list[BriefRow]]:
    """The paragraph with every row applied, and the rows that could not be placed in it."""
    text, missed = _flat(element.text), []
    items = element.ingredients.items if element.ingredients else []
    for row in rows:
        current, new = _flat(row.current), _flat(row.new)
        if current == "(not listed)":
            last = _flat(items[-1].raw) if items else ""
            if last and last in text:
                text = text.replace(last, f"{last}, {new}", 1)
            else:
                missed.append(row)
        elif current not in text:
            missed.append(row)
        elif new == REMOVE:
            text = _remove_item(text, current)
        else:
            text = text.replace(current, new, 1)
    return text, missed


def plan(
    rows: list[BriefRow], elements: list[LogicalElement], page=None, panels=()
) -> tuple[list[Edit], list[NotDrawn]]:
    """`page` (the artwork) limits removal to each element's own words; `panels` give room to spill into."""
    by_id = {e.id: e for e in elements}
    panel_of = {p.id: p for p in panels}
    edits: list[Edit] = []
    paragraphs: dict[str, list[BriefRow]] = {}
    done: dict[str, Edit] = {}
    not_drawn: list[NotDrawn] = []

    def where(e: LogicalElement) -> dict:
        p = panel_of.get(e.panel_id)
        words = [tuple(b) for _, b in own_words(page, e)] if page is not None else []
        return {"words": words, "panel": tuple(p.bbox) if p else None, "on_pdp": bool(p and p.is_pdp)}

    def add(row: BriefRow, e: LogicalElement, mode: Mode, **kw) -> None:
        if e.id in done:  # one drawing per element; a second row on it only adds its number
            edit = done[e.id]
            edit.rows.append(row.n)
            if edit.label:
                edit.label = f"{', '.join(map(str, edit.rows))}:{edit.label.split(':', 1)[1]}"
            return
        box = e.union_bbox if mode == "remove" and e.kind in BADGE_KINDS else e.bbox
        edit = Edit(rows=[row.n], element_id=e.id, kind=e.kind, mode=mode, bbox=tuple(box), **where(e), **kw)
        edits.append(edit)
        done[e.id] = edit

    for row in rows:
        if row.status == "REJECTED":
            continue
        if not row.element_ids and not row.location.startswith(
            ("Content sheet", "Whole pack", "To be located")
        ):
            not_drawn.append(NotDrawn(row=row.n, element=row.element, why=f"new element: {row.location}"))
        for eid in row.element_ids:
            e = by_id.get(eid)
            if e is None or not e.visible:
                continue
            if eid in done and done[eid].mode not in ("mark", "placeholder"):
                continue
            new = row.new.strip()
            guessed = row.confidence == "AI_SUGGESTED" and row.status != "EDITED"
            if e.kind == "ingredients" and not guessed:
                paragraphs.setdefault(eid, []).append(row)
            elif e.kind in NUTRITION_KINDS and page is not None and _single_value(row, e, page):
                # one short value inside the table (a size, a count): drawn in place when it is label-ready
                box = _single_value(row, e, page)
                ready = not is_open(new) and "(" not in new and not guessed
                edits.append(
                    Edit(
                        rows=[row.n],
                        element_id=f"{e.id}:{row.n}",
                        kind=e.kind,
                        mode="replace" if ready else "placeholder",
                        bbox=box,
                        text=new if ready else "",
                        label="" if ready else f"{row.n}: {new[:30]}",
                        words=[box] if ready else [],
                        note="one value inside the nutrition table" if ready else "value to confirm",
                    )  # fmt: skip
                )
            elif e.kind in NUTRITION_KINDS:
                add(
                    row,
                    e,
                    "mark",
                    label=f"{row.n}: new values to come",
                    note="nutrition values are never typeset",
                )
            elif guessed:
                add(row, e, "mark", label=f"{row.n}: check", note="model suggestion: confirm before drawing")
            elif new.lower().startswith("keep"):
                continue
            elif is_open(new) or row.deferred:
                label = "barcode: awaiting GS1" if "GS1" in new else "TBD"
                add(row, e, "placeholder", label=f"{row.n}: {label}", note="value still open")
            elif new.lower() in (REMOVE, "remove"):
                add(row, e, "remove", note="removed")
            else:
                add(row, e, "replace", text=new)

    for eid, its_rows in paragraphs.items():
        e = by_id[eid]
        text, missed = ingredient_paragraph(e, its_rows)
        placed = [r.n for r in its_rows if r not in missed]
        if placed:
            edits.append(
                Edit(
                    rows=placed,
                    element_id=eid,
                    kind=e.kind,
                    mode="replace",
                    bbox=tuple(e.bbox),
                    text=text,
                    note="whole ingredient paragraph re-flowed",
                    **where(e),
                )  # fmt: skip
            )
        for r in missed:
            edits.append(
                Edit(
                    rows=[r.n],
                    element_id=eid,
                    kind=e.kind,
                    mode="mark",
                    bbox=tuple(e.bbox),
                    label=f"{r.n}: see brief",
                    note="the current text was not found in the paragraph",
                )  # fmt: skip
            )
    return edits, not_drawn


def _single_value(row: BriefRow, e: LogicalElement, page) -> tuple[float, float, float, float] | None:
    """The box of one short value (a number, a size) inside a table element, or None."""
    current = row.current.strip()
    if not current or len(current) > 16 or len(current.split()) > 2:
        return None
    from esko_brief.export.boxes import targets

    found = [box for _, _, box, narrowed in targets([row], [e], page) if narrowed]
    return tuple(found[0]) if found else None
