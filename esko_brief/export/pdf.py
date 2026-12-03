"""Annotated artwork: a copy of the input PDF with one numbered box per element of each row, plus a legend.

The boxes are real PDF annotations (their popup holds the row). The number badges are page content on
their own layer, so they can be switched off. The input file is only read.
"""

from __future__ import annotations

from pathlib import Path

import pymupdf

from esko_brief.export.boxes import targets
from esko_brief.export.common import (
    COLOURS,
    CONFIDENCE_LABELS,
    DRAFT_LABEL,
    QUESTION_TYPES,
    decision_label,
    is_draft,
    ordered,
    plain_location,
)
from esko_brief.model.elements import LogicalElement
from esko_brief.pipeline.impact_engine import BriefRow
from esko_brief.pipeline.questions import Question
from esko_brief.text_norm import words

PAGE_W, PAGE_H, MARGIN = 842, 595, 36  # A4 landscape
SIZE, LEADING = 8.5, 11
COLUMNS = (("#", 24), ("Element", 130), ("Current -> New", 510), ("Decision", 106))
# the legend uses the built-in Helvetica, which has no arrows, long dashes or curly quotes
ASCII = str.maketrans({"→": "->", "–": "-", "—": "-", "−": "-", "‘": "'", "’": "'", "“": '"', "”": '"',
                       "•": "-", "…": "...", "≤": "<=", "≥": ">="})  # fmt: skip


def _rgb(confidence: str) -> tuple[float, ...]:
    return tuple(v / 255 for v in COLOURS[confidence])


def annotated_pdf(
    pdf: Path,
    rows: list[BriefRow],
    questions: list[Question],
    elements: list[LogicalElement],
    *,
    finalised: bool,
    after: tuple[bytes, list[str]] | None = None,
) -> bytes:
    """`after`: the mock-up image and its copy-fit lines (esko_brief.preview), added as page 2."""
    doc = pymupdf.open(stream=Path(pdf).read_bytes(), filetype="pdf")
    page = doc[0]  # the extractor reads page 1 only
    page.wrap_contents()
    layer = doc.add_ocg("Brief callouts")
    radius, taken = 8.0, []
    boxes = targets(rows, elements, page)  # before any badge adds words to the page
    for row, element, bbox, _ in boxes:
        colour = _rgb(row.confidence)
        box = pymupdf.Rect(bbox)
        annot = page.add_rect_annot(box)
        annot.set_colors(stroke=colour)
        annot.set_border(width=1.2, dashes=None if element.visible else [4, 3])
        annot.set_info(
            title=f"Row {row.n}",
            subject=CONFIDENCE_LABELS[row.confidence],
            content="\n".join(
                [
                    f"Element: {row.element}",
                    f"Current: {row.current}",
                    f"New: {row.new}",
                    f"Decision: {decision_label(row)}",
                    f"Reason: {row.reason}",
                    f"Source: {row.source}",
                ]
            ),
        )
        annot.set_popup(pymupdf.Rect(box.x1, box.y0, box.x1 + 220, box.y0 + 140))
        annot.set_open(False)
        annot.update()
        _badge(page, box, str(row.n), colour, radius, taken, layer)
    if after is not None:
        _after_page(doc, after[0])
    _legend(
        doc, rows, questions, {r.n for r, *_ in boxes}, is_draft(rows, finalised), after[1] if after else None
    )
    data = doc.tobytes(deflate=True)
    doc.close()
    return data


def _badge(page, box, label, colour, radius, taken, layer) -> None:
    """A numbered dot outside the box's top-left corner, moved right past earlier dots."""
    bounds = pymupdf.Rect(0, 0, page.cropbox.width, page.cropbox.height)
    x = min(max(box.x0 - radius, radius), bounds.x1 - radius)
    y = min(max(box.y0 - radius, radius), bounds.y1 - radius)
    while any(abs(x - a) < 2 * radius and abs(y - b) < 2 * radius for a, b in taken):
        x += 2 * radius
    taken.append((x, y))
    page.draw_circle((x, y), radius, color=(1, 1, 1), fill=colour, width=0.8, oc=layer)
    width = pymupdf.get_text_length(label, fontname="hebo", fontsize=9)
    page.insert_text((x - width / 2, y + 3.2), label, fontname="hebo", fontsize=9, color=(1, 1, 1), oc=layer)


def _plain(text: str) -> str:
    text = " ".join(str(text).translate(ASCII).split())
    return text.encode("latin-1", "replace").decode("latin-1")


def _wrap(text: str, width: float, font: str = "helv", size: float = SIZE) -> list[str]:
    def fits(s: str) -> bool:
        return pymupdf.get_text_length(s, fontname=font, fontsize=size) <= width

    lines, line = [], ""
    for word in _plain(text).split(" "):
        candidate = f"{line} {word}".strip()
        if fits(candidate):
            line = candidate
            continue
        if line:
            lines.append(line)
        while not fits(word):
            cut = next(i for i in range(len(word) - 1, 0, -1) if fits(word[:i]))
            lines.append(word[:cut])
            word = word[cut:]
        line = word
    return [*lines, line]


class _Legend:
    """Writes lines downwards and starts a new page when one is full."""

    def __init__(self, doc: pymupdf.Document, draft: bool):
        self.doc, self.draft = doc, draft
        self.new_page()

    def new_page(self) -> None:
        self.page = self.doc.new_page(width=PAGE_W, height=PAGE_H)
        self.y = MARGIN + 14
        self.page.insert_text((MARGIN, self.y), "Revision brief - legend", fontname="hebo", fontsize=14)
        if self.draft:
            self.page.insert_text((PAGE_W - MARGIN - 220, self.y), _plain(DRAFT_LABEL), fontname="hebo",
                                  fontsize=16, color=(0.8, 0, 0))  # fmt: skip
        self.y += 22

    def room(self, height: float) -> None:
        if self.y + height > PAGE_H - MARGIN:
            self.new_page()

    def line(self, text: str, x: float = MARGIN, font: str = "helv", size: float = SIZE) -> None:
        for part in _wrap(text, PAGE_W - MARGIN - x, font, size):
            self.room(size + 3)
            self.page.insert_text((x, self.y), part, fontname=font, fontsize=size)
            self.y += size + 3

    def cells(self, texts: list[str], font: str = "helv") -> None:
        wrapped = [_wrap(t, w - 8, font) for t, (_, w) in zip(texts, COLUMNS, strict=True)]
        for k in range(max(map(len, wrapped))):
            self.room(LEADING)
            x = MARGIN
            for lines, (_, width) in zip(wrapped, COLUMNS, strict=True):
                if k < len(lines):
                    self.page.insert_text((x, self.y), lines[k], fontname=font, fontsize=SIZE)
                x += width
            self.y += LEADING
        self.page.draw_line((MARGIN, self.y - 7), (PAGE_W - MARGIN, self.y - 7), color=(0.8, 0.8, 0.8))
        self.y += 4


def _after_page(doc, image: bytes) -> None:
    """The mock-up as page 2, at the artwork page's size: an image, so the artwork's layers do not apply."""
    first = doc[0].rect
    page = doc.new_page(1, width=first.width, height=first.height)
    page.insert_image(page.rect, stream=image, keep_proportion=True)


def _legend(doc, rows, questions, on_artwork: set[int], draft: bool, after_lines=None) -> None:
    out = _Legend(doc, draft)
    x = MARGIN
    for confidence, label in CONFIDENCE_LABELS.items():
        out.page.draw_rect(pymupdf.Rect(x, out.y - 8, x + 10, out.y + 1), fill=_rgb(confidence), color=None)
        out.page.insert_text((x + 15, out.y), label, fontname="helv", fontsize=SIZE)
        x += 110
    out.page.insert_text((x, out.y), "Dashed box = hidden on the artwork", fontname="helv", fontsize=SIZE)
    out.y += 22

    out.cells([name for name, _ in COLUMNS], font="hebo")
    for r in rows:
        out.cells([str(r.n), r.element, f"{r.current} → {r.new}", decision_label(r)])

    out.y += 8
    out.line("Rows not on the artwork", font="hebo", size=10)
    off = [r for r in rows if r.n not in on_artwork and r.status != "REJECTED"]
    for r in off:
        out.line(f"{r.n}. {r.element} ({plain_location(r.location)})")
    if not off:
        out.line("None.")

    out.y += 8
    out.line("Open questions", font="hebo", size=10)
    waiting = ordered([q for q in questions if not q.answer])
    group = None
    for q in waiting:
        if q.group != group:
            group = q.group
            out.line(QUESTION_TYPES[group], font="hebo")
        out.line(f"- {q.text}")
    if not waiting:
        out.line("None.")

    if after_lines:
        out.y += 8
        out.line("After mock-up (page 2): copy-fit and what was drawn", font="hebo", size=10)
        for text in after_lines:
            out.line(f"- {text}")


def misplaced(
    data: bytes, source: Path, rows: list[BriefRow], elements: list[LogicalElement]
) -> tuple[int, list[str]]:
    """Check the exported boxes: (number of boxes expected, what is wrong with them).

    Each annotation must sit on the box worked out from `source`. The words of the current value (narrowed
    box) or of the element (whole box) must be readable inside it; a graphic or barcode has no words to read.
    """
    with pymupdf.open(source) as original:
        expected = targets(rows, elements, original[0])
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        page = doc[0]
        annots = list(page.annots(types=[pymupdf.PDF_ANNOT_SQUARE]))[-len(expected) :] if expected else []
        wrong = []
        if len(annots) < len(expected):
            wrong.append(f"{len(expected) - len(annots)} annotation(s) missing")
        for annot, (row, element, box, narrowed) in zip(annots, expected, strict=False):
            ok = all(abs(a - b) <= 3 for a, b in zip(annot.rect, box, strict=True))
            # a barcode's text is its decoded value, not words printed on the page
            text = row.current if narrowed else "" if element.kind == "barcode" else element.text
            ok = ok and set(words(text)) <= set(words(page.get_textbox(annot.rect)))
            if not ok:
                wrong.append(f"row {row.n} ({element.id}, {element.kind})")
    return len(expected), wrong
