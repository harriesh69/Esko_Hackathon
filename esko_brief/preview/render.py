"""Draw the 'after' mock-up: a copy of the artwork with the brief applied. Not print-ready.

Based on Harriesh's phase-8 add-on. Old text is removed with a redaction (text only: the artwork's graphics and
images stay), so the copy holds the new text and nothing of the old. New text uses the pack's own embedded font
when possible and is never set below the legibility floor; text that does not fit spills below its space inside
a red dashed outline.
"""

from __future__ import annotations

from pathlib import Path

import pymupdf
from pydantic import BaseModel

from esko_brief.preview.copyfit import CopyFit, check
from esko_brief.preview.fonts import SpanStyle, embedded_font, region_style
from esko_brief.preview.plan import Edit

ALIGN = {
    "left": pymupdf.TEXT_ALIGN_LEFT,
    "center": pymupdf.TEXT_ALIGN_CENTER,
    "right": pymupdf.TEXT_ALIGN_RIGHT,
    "justify": pymupdf.TEXT_ALIGN_JUSTIFY,
}
RED, AMBER = (0.75, 0.22, 0.17), (0.85, 0.55, 0.05)
TITLE = "AFTER - mock-up of the revision brief, not print-ready"
KIND_NAMES = {
    "net_qty": "net quantity", "nutrition_panel_us": "Nutrition Facts panel", "nutrition_strip_eu": "EU nutrition strip",
    "nutrition_table_eu": "EU nutrition table", "marketing_copy": "marketing copy", "claim_badge": "claim badge",
    "claim_text": "claim", "product_name": "product name", "barcode": "barcode", "ingredients": "ingredients",
}  # fmt: skip


class EditReport(BaseModel):
    edit: Edit
    copyfit: CopyFit | None = None
    size_used: float | None = None

    def line(self) -> str:
        rows = ", ".join(map(str, self.edit.rows))
        what = KIND_NAMES.get(self.edit.kind, self.edit.kind.replace("_", " "))
        if self.copyfit:
            return f"Row {rows} ({what}): {self.copyfit.summary()}"
        return f"Row {rows} ({what}): {self.edit.note}"


def _background(pix: pymupdf.Pixmap, box: pymupdf.Rect) -> tuple[float, float, float]:
    """Median colour of a ring just outside the box (the pixmap is at 72 dpi: 1 px = 1 pt)."""
    samples = []
    x0, y0, x1, y1 = (int(v) for v in box)
    step_x, step_y = max(1, (x1 - x0) // 16), max(1, (y1 - y0) // 16)
    points = [(x, y) for x in range(x0, x1 + 1, step_x) for y in (y0 - 3, y1 + 3)]
    points += [(x, y) for y in range(y0, y1 + 1, step_y) for x in (x0 - 3, x1 + 3)]
    for x, y in points:
        if 0 <= x < pix.width and 0 <= y < pix.height:
            samples.append(pix.pixel(x, y)[:3])
    if not samples:
        return (1.0, 1.0, 1.0)
    return tuple(sorted(s[i] for s in samples)[len(samples) // 2] / 255 for i in range(3))


def _fontname(page: pymupdf.Page, style: SpanStyle) -> str:
    if not style.font_fallback:
        content = embedded_font(page.parent, style.embedded_font_xref)
        if content:
            name = f"emb{style.embedded_font_xref}"
            page.insert_font(fontname=name, fontbuffer=content)
            return name
    return style.fallback_font_name


def _placeholder(page: pymupdf.Page, box: pymupdf.Rect, label: str, colour) -> None:
    shape = page.new_shape()
    shape.draw_rect(box)
    shape.finish(color=colour, fill=(0.99, 0.95, 0.92), width=1.0, dashes="[3 2] 0")
    x = box.x0 - box.height
    while x < box.x1:  # hatching, clipped to the box
        a, b = (
            pymupdf.Point(max(x, box.x0), box.y1 - max(0, box.x0 - x)),
            pymupdf.Point(min(x + box.height, box.x1), box.y0 + max(0, x + box.height - box.x1)),
        )
        shape.draw_line(a, b)
        x += 6
    shape.finish(color=colour, width=0.4)
    shape.commit()
    _label(page, box, label, colour)


def _label(page: pymupdf.Page, box: pymupdf.Rect, label: str, colour) -> None:
    size = 6.5
    width = pymupdf.get_text_length(label, fontname="hebo", fontsize=size) + 4
    tag = pymupdf.Rect(box.x0, box.y0 - size - 3, box.x0 + width, box.y0)
    page.draw_rect(tag, color=None, fill=colour)
    page.insert_text((tag.x0 + 2, tag.y1 - 2), label, fontname="hebo", fontsize=size, color=(1, 1, 1))


def _set_text(
    page: pymupdf.Page, box: pymupdf.Rect, text: str, style: SpanStyle, fit: CopyFit, panel=None
) -> float:
    font = _fontname(page, style)
    args = {"fontname": font, "color": style.color_rgb, "align": ALIGN[style.alignment],
            "lineheight": style.line_height_ratio}  # fmt: skip
    area = pymupdf.Rect(box.x0 - 0.5, box.y0 - 0.5, box.x1 + 0.5, box.y1 + 1.5)
    if fit.status == "OVERFLOW":
        if panel is not None:  # spill sideways first, to the panel's edge, then down
            area.x1 = max(area.x1, pymupdf.Rect(panel).x1 - 6)
        else:
            area.y1 += fit.extra_height + fit.size
    size, left = fit.size, -1.0
    # PyMuPDF's own line breaking is a little tighter than the measurement: step down, never below the floor
    for attempt in range(60):
        left = page.insert_textbox(area, text, fontsize=size, **args)
        if left >= 0:
            break
        if size - 0.25 >= fit.min_legible:
            size = round(size - 0.25, 2)
        elif attempt < 40:
            area.y1 += size * style.line_height_ratio
        else:  # a word wider than the space: let the line run past it
            area.x1 += size * 4
    if fit.status == "OVERFLOW" or area.x1 > box.x1 + 2 or area.y1 - max(left, 0) > box.y1 + 2:
        spill = pymupdf.Rect(box.x0 - 1, box.y0 - 1, area.x1 + 1, max(box.y1, area.y1 - max(left, 0)) + 1)
        page.draw_rect(spill, color=RED, width=0.8, dashes="[3 2] 0")
    return size


def technical_layers(model) -> list[int]:
    """Dimension texts, panel guides and other non-print layers; the cut and crease lines stay."""
    return [o.xref for o in model.ocgs if o.role == "structural"]


def render_after(
    pdf: Path | bytes,
    edits: list[Edit],
    pdp_area_pt2: float | None = None,
    hide_layers=(),
    title: str = TITLE,
):
    """A new document whose first page is the mock-up, and one report per edit."""
    data = pdf if isinstance(pdf, bytes) else Path(pdf).read_bytes()
    doc = pymupdf.open(stream=data, filetype="pdf")
    if hide_layers:
        off = [x for x in hide_layers if x in doc.get_ocgs()]
        doc.set_layer(-1, on=[x for x in doc.get_ocgs() if x not in off], off=off)
        doc = pymupdf.open(stream=doc.tobytes(), filetype="pdf")  # the new default is read on open
    page = doc[0]
    page.wrap_contents()
    pix = page.get_pixmap(dpi=72, alpha=False)
    # measure everything on the untouched page: the style is read from the old text
    measured = {}
    for k, e in enumerate(edits):
        if e.mode == "replace":
            style = region_style(page, e.bbox, e.text)
            area = pdp_area_pt2 if e.on_pdp else None  # the PDP type-size table applies on the PDP only
            measured[k] = (style, check(page, e.bbox, e.text, e.kind, style, area))
    for e in edits:
        if e.mode in ("replace", "remove"):
            # only the element's own words: dieline labels and hidden text in the same place stay whole
            for r in map(pymupdf.Rect, e.words or [e.bbox]):
                page.add_redact_annot(
                    pymupdf.Rect(r.x0 + 0.2, r.y0 + 0.4, r.x1 - 0.2, r.y1 - 0.4), fill=False
                )
    page.apply_redactions(
        images=pymupdf.PDF_REDACT_IMAGE_NONE,
        graphics=pymupdf.PDF_REDACT_LINE_ART_NONE,
        text=pymupdf.PDF_REDACT_TEXT_REMOVE,
    )
    reports = []
    for k, e in enumerate(edits):
        box = pymupdf.Rect(e.bbox)
        if e.mode == "replace":
            style, fit = measured[k]
            size = _set_text(page, box, e.text, style, fit, e.panel)
            reports.append(EditReport(edit=e, copyfit=fit, size_used=size))
            continue
        if e.mode == "remove":
            if e.kind in ("claim_badge", "mark", "logo"):  # the badge shape goes too
                page.draw_rect(box + (-1, -1, 1, 1), color=None, fill=_background(pix, box))
        elif e.mode == "placeholder":
            _placeholder(page, box, e.label, RED)
        else:
            page.draw_rect(box, color=AMBER, width=1.0, dashes="[4 2] 0")
            _label(page, box, e.label, AMBER)
        reports.append(EditReport(edit=e))
    if title:
        page.insert_text((12, 22), title, fontname="hebo", fontsize=14, color=RED)
    return doc, reports


def after_png(
    pdf: Path | bytes,
    edits: list[Edit],
    pdp_area_pt2: float | None = None,
    zoom: float = 1.6,
    hide_layers=(),
    title: str = TITLE,
):
    doc, reports = render_after(pdf, edits, pdp_area_pt2, hide_layers, title)
    png = doc[0].get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False).tobytes("png")
    doc.close()
    return png, reports
