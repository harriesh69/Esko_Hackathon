"""Verify mode: is version 2 of the artwork what the approved brief asked for?

No model is used. Version 2 is read by position on the same dieline: each brief row is checked where its
element was on version 1 (new value there, old value gone), every do-not-change element must read the same,
the barcode is decoded, and any other line of text that differs is reported as an unexpected change.
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import Literal

import numpy as np
import pymupdf
from pydantic import BaseModel

from esko_brief.extract.barcode import _decode
from esko_brief.model.elements import LogicalElement
from esko_brief.pipeline.brief_builder import Keep
from esko_brief.pipeline.impact_engine import BriefRow
from esko_brief.preview.plan import NUTRITION_KINDS, REMOVE, is_open
from esko_brief.text_norm import words

Status = Literal["PASS", "FAIL", "WARN", "NOT_CHECKED"]
MARGIN = 14.0  # pt around an element: re-set text may sit a little off the old spot
GRAPHIC_DIFF = 12.0  # mean absolute pixel difference (0-255) above which a graphic counts as changed


class Check(BaseModel):
    status: Status
    what: str  # "row 14", "do not change", "unexpected change", "barcode"
    element: str
    expected: str
    found: str
    detail: str = ""
    bbox: tuple[float, float, float, float] | None = None
    row: int | None = None


class VerifyReport(BaseModel):
    checks: list[Check]
    same_page_size: bool

    def counts(self) -> dict[str, int]:
        c = Counter(k.status for k in self.checks)
        return {s: c.get(s, 0) for s in ("FAIL", "WARN", "PASS", "NOT_CHECKED")}

    def headline(self) -> str:
        c = self.counts()
        verdict = "NOT READY" if c["FAIL"] else ("REVIEW" if c["WARN"] else "MATCHES THE BRIEF")
        return (
            f"{verdict}: {c['FAIL']} fail, {c['WARN']} warn, {c['PASS']} pass, {c['NOT_CHECKED']} not checked"
        )


def squash(text: str) -> str:
    return "".join(words(text))


class Page:
    """The words of one page, for text-in-a-region questions."""

    def __init__(self, page: pymupdf.Page, ignore: list[tuple[pymupdf.Rect, str]] = ()):
        self.page = page
        self.ignore = list(ignore)  # dieline labels (area, squashed text): not artwork
        # the PDF's own block / line / word order: sorting by position scrambles re-flowed and curved text
        self.words = [
            w
            for w in sorted(page.get_text("words"), key=lambda w: (w[5], w[6], w[7]))
            if not self._ignored(pymupdf.Rect(w[:4]), w[4])
        ]

    def _ignored(self, rect: pymupdf.Rect, text: str) -> bool:
        """A word, or a cut piece of one, that belongs to a dieline label at this spot."""
        centre, key = (rect.tl + rect.br) / 2, squash(text)
        return bool(key) and any(r.contains(centre) and key in label for r, label in self.ignore)

    def text_in(self, area: pymupdf.Rect) -> str:
        return " ".join(
            w[4] for w in self.words if area.contains(pymupdf.Point((w[0] + w[2]) / 2, (w[1] + w[3]) / 2))
        )

    def bag(self, area: pymupdf.Rect) -> Counter:
        """The words in an area, ignoring order."""
        return Counter(words(self.text_in(area)))

    def has(self, area: pymupdf.Rect, value: str) -> bool:
        return bool(squash(value)) and squash(value) in squash(self.text_in(area))

    def has_anywhere(self, value: str) -> bool:
        return self.has(self.page.rect, value)

    def lines(self) -> list[tuple[str, pymupdf.Rect]]:
        out = []
        for block in self.page.get_text("dict", flags=pymupdf.TEXTFLAGS_TEXT)["blocks"]:
            for line in block.get("lines", []):
                text = "".join(s["text"] for s in line["spans"]).strip()
                if squash(text) and not self._ignored(pymupdf.Rect(line["bbox"]), text):
                    out.append((text, pymupdf.Rect(line["bbox"])))
        return out


def _area(box, panel=None) -> pymupdf.Rect:
    """Where re-set text may land: longer copy runs on to the side and below. Kept inside the panel."""
    b = pymupdf.Rect(box)
    dx, dy = MARGIN + max(b.width * 0.75, 120), MARGIN + max(b.height * 1.5, 24)
    r = pymupdf.Rect(b.x0 - dx, b.y0 - MARGIN, b.x1 + dx, b.y1 + dy)
    return r & pymupdf.Rect(panel) if panel else r


def _graphic_diff(a: pymupdf.Page, b: pymupdf.Page, box) -> float:
    def grey(page):
        pix = page.get_pixmap(dpi=50, clip=pymupdf.Rect(box), alpha=False, colorspace=pymupdf.csGRAY)
        return np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width).astype(float)

    x, y = grey(a), grey(b)
    if x.shape != y.shape or x.size == 0:
        return 255.0
    return float(np.abs(x - y).mean())


def _decoded(page: pymupdf.Page, box) -> str | None:
    res, _ = _decode(page, pymupdf.Rect(box) + (-20, -20, 20, 20))
    return "".join(ch for ch in res.text if ch.isdigit()) if res else None


def _gtin(text: str) -> str:
    """UPC-A and EAN-13 spellings of one code compare equal: digits without leading zeros."""
    return "".join(ch for ch in text if ch.isdigit()).lstrip("0")


def _new_value(new: str) -> str:
    """The part of a value that must be printed: open parts like '(TBD%)' are not checked."""
    return new.replace("(TBD%)", "").replace("TBD", "").strip()


def check_row(row: BriefRow, e: LogicalElement, v1: Page, v2: Page, panel) -> Check:
    base = {"what": f"row {row.n}", "element": row.element, "row": row.n, "bbox": tuple(e.bbox)}
    area = _area(e.union_bbox, panel)
    new, current = row.new.strip(), row.current.strip()
    if e.kind == "barcode":
        code = _decoded(v2.page, e.bbox)
        if is_open(new) or row.deferred:
            if code and _gtin(code) == _gtin(current):
                return Check(status="FAIL", expected="old barcode removed (placeholder)", found=f"old code {code}",
                             detail="the brief says to leave the barcode empty until the new code arrives", **base)  # fmt: skip
            return Check(
                status="PASS", expected="placeholder, no old code", found=code or "no barcode", **base
            )
        ok = code is not None and _gtin(code) == _gtin(new)
        return Check(status="PASS" if ok else "FAIL", expected=new, found=code or "no barcode read", **base)
    if e.kind in NUTRITION_KINDS:
        return Check(
            status="NOT_CHECKED", expected=new, found="", detail="nutrition values: check by hand", **base
        )
    if row.confidence == "AI_SUGGESTED" and row.status != "EDITED":
        return Check(
            status="NOT_CHECKED", expected=new, found="", detail="model suggestion, not a value", **base
        )
    if new.lower().startswith("keep"):
        same = squash(v1.text_in(_area(e.bbox))) == squash(v2.text_in(_area(e.bbox)))
        return Check(status="PASS" if same else "FAIL", expected="unchanged", found="unchanged" if same else
                     v2.text_in(area)[:120], **base)  # fmt: skip
    if row.deferred or (is_open(new) and not _new_value(new)):
        return Check(
            status="NOT_CHECKED", expected=new, found="", detail="value still open in the brief", **base
        )
    old_there = current not in ("(not listed)", "(none)") and v2.has(area, current)
    if new.lower() in (REMOVE, "remove"):
        return Check(status="FAIL" if old_there else "PASS", expected="removed",
                     found="still printed" if old_there else "removed", **base)  # fmt: skip
    wanted = _new_value(new)
    here = v2.has(area, wanted)
    # the new value may contain the old one ("Oats" -> "Oats (2%)"): then the old one is expected to be there
    old_left = old_there and squash(current) not in squash(wanted)
    if here and not old_left:
        open_note = " (open parts not checked)" if wanted != new else ""
        return Check(status="PASS", expected=new, found=wanted + open_note, **base)
    if here:
        return Check(status="FAIL", expected=new, found="new value added but the old one is still printed",
                     detail=f"old: {current[:80]}", **base)  # fmt: skip
    if v2.has_anywhere(wanted):
        return Check(status="WARN", expected=new, found="found elsewhere on the page, not where the old value was",
                     detail="check the position", **base)  # fmt: skip
    found = "old value still printed" if old_there else (v2.text_in(_area(e.bbox))[:120] or "nothing")
    return Check(status="FAIL", expected=new, found=found, **base)


def check_kept(keep: Keep, e: LogicalElement, v1: Page, v2: Page) -> Check:
    base = {"what": "do not change", "element": f"{keep.element}: {keep.text[:50]}", "bbox": tuple(e.bbox)}
    exact = pymupdf.Rect(e.bbox) + (-1, -1, 1, 1)
    before = v1.bag(exact)
    if before:
        # order is not compared (curved and re-stacked text reorder) and re-wrapping is allowed: no word may
        # go missing from around the element, and no new word may appear in its place
        near = _area(e.bbox)
        missing, added = before - v2.bag(near), v2.bag(exact) - v1.bag(near)
        same = not missing and not added
        found = "unchanged" if same else (v2.text_in(exact) or v2.text_in(near) or "missing")[:120]
        return Check(
            status="PASS" if same else "FAIL", expected=keep.text or "(graphic)", found=found, **base
        )
    diff = _graphic_diff(v1.page, v2.page, e.bbox)
    if diff > GRAPHIC_DIFF:
        return Check(status="WARN", expected="graphic unchanged", found=f"looks different (difference {diff:.0f})",
                     detail="compare the two versions by eye", **base)  # fmt: skip
    return Check(status="PASS", expected="graphic unchanged", found="unchanged", **base)


def unexpected(v1: Page, v2: Page, covered: list[pymupdf.Rect]) -> list[Check]:
    """Lines of text that differ between the versions outside every element the brief touches."""

    def outside(rect: pymupdf.Rect) -> bool:
        centre = (rect.tl + rect.br) / 2
        return not any(c.contains(centre) for c in covered)

    before = Counter(squash(t) for t, r in v1.lines() if outside(r))
    out = []
    for text, rect in v2.lines():
        key = squash(text)
        if not outside(rect):
            continue
        if before[key] > 0:
            before[key] -= 1
            continue
        if not (
            Counter(words(text)) - v1.bag(rect + (-120, -30, 120, 30))
        ):  # same words, wrapped differently
            continue
        old = v1.text_in(rect + (-2, -2, 2, 2))
        out.append(Check(status="FAIL", what="unexpected change", element="text not in the brief",
                         expected=old[:120] or "(nothing here)", found=text[:120], bbox=tuple(rect)))  # fmt: skip
    return out


def verify(
    v1_pdf: Path | bytes,
    v2_pdf: Path | bytes,
    rows: list[BriefRow],
    keep: list[Keep],
    elements: list[LogicalElement],
    panels=(),
) -> VerifyReport:
    def open_pdf(p):
        return pymupdf.open(stream=p, filetype="pdf") if isinstance(p, bytes) else pymupdf.open(p)

    with open_pdf(v1_pdf) as d1, open_pdf(v2_pdf) as d2:
        p1, p2 = d1[0], d2[0]
        same = abs(p1.rect.width - p2.rect.width) < 2 and abs(p1.rect.height - p2.rect.height) < 2
        labels = [(pymupdf.Rect(e.bbox), squash(e.text)) for e in elements if e.kind == "dieline_label"]
        v1, v2 = Page(p1, labels), Page(p2, labels)
        by_id = {e.id: e for e in elements}
        panel_of = {p.id: p.bbox for p in panels}
        checks, covered = [], []
        for row in rows:
            if row.status == "REJECTED":
                continue
            on_art = [by_id[i] for i in row.element_ids if i in by_id and by_id[i].visible]
            if not on_art:
                checks.append(Check(status="NOT_CHECKED", what=f"row {row.n}", element=row.element, row=row.n,
                                    expected=row.new, found="", detail=f"not on the artwork ({row.location})"))  # fmt: skip
                continue
            for e in on_art:
                checks.append(check_row(row, e, v1, v2, panel_of.get(e.panel_id)))
                covered.append(_area(e.union_bbox, panel_of.get(e.panel_id)))
        for k in keep:
            e = by_id.get(k.element_id)
            if e is not None:
                checks.append(check_kept(k, e, v1, v2))
                covered.append(pymupdf.Rect(e.bbox) + (-1, -1, 1, 1))
        checks += unexpected(v1, v2, covered)
    order = {"FAIL": 0, "WARN": 1, "PASS": 2, "NOT_CHECKED": 3}
    checks.sort(key=lambda c: (order[c.status], c.row or 999))
    return VerifyReport(checks=checks, same_page_size=same)
