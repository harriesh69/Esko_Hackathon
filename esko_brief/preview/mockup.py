"""One call for the UI and the exports: brief rows -> the 'after' mock-up (image or PDF) and its report."""

from __future__ import annotations

from pathlib import Path

import pymupdf
from pydantic import BaseModel

from esko_brief.pipeline.classify import ClassifyResult
from esko_brief.pipeline.impact_engine import BriefRow
from esko_brief.preview.plan import NotDrawn, plan
from esko_brief.preview.render import EditReport, render_after, technical_layers


class Mockup(BaseModel):
    reports: list[EditReport]
    not_drawn: list[NotDrawn]

    def lines(self) -> list[str]:
        out = [r.line() for r in sorted(self.reports, key=lambda r: min(r.edit.rows))]
        out += [
            f"Row {n.row} ({n.element}): not drawn, {n.why}; the designer places it" for n in self.not_drawn
        ]
        return out

    def warnings(self) -> list[str]:
        return [r.line() for r in self.reports if r.copyfit and r.copyfit.status != "FITS"]


def _pdp_area(result: ClassifyResult) -> float | None:
    return next((p.area for p in result.model.panels if p.is_pdp), None)


def render(result: ClassifyResult, rows: list[BriefRow], pdf: Path | bytes, title: str | None = None):
    """(document, Mockup). The caller closes the document."""
    edits, not_drawn = plan(rows, result.elements.elements, result.ctx.art_doc[0], result.model.panels)
    kw = {} if title is None else {"title": title}
    doc, reports = render_after(pdf, edits, _pdp_area(result), technical_layers(result.model), **kw)
    return doc, Mockup(reports=reports, not_drawn=not_drawn)


def mockup_png(result: ClassifyResult, rows: list[BriefRow], pdf: Path | bytes, zoom: float = 1.6):
    doc, info = render(result, rows, pdf)
    png = doc[0].get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False).tobytes("png")
    doc.close()
    return png, info


def mockup_jpeg(result: ClassifyResult, rows: list[BriefRow], pdf: Path | bytes, dpi: int = 150):
    """A compact image for the PDF export's 'after' page."""
    doc, info = render(result, rows, pdf)
    jpg = doc[0].get_pixmap(dpi=dpi, alpha=False).tobytes("jpeg", jpg_quality=85)
    doc.close()
    return jpg, info


def before_png(result: ClassifyResult, pdf: Path | bytes, zoom: float = 1.6) -> bytes:
    """The artwork as it is, with the same layers hidden as the mock-up, for a fair side by side."""
    doc, _ = render_after(pdf, [], None, technical_layers(result.model), title="")
    png = doc[0].get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False).tobytes("png")
    doc.close()
    return png
