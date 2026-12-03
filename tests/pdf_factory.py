"""Builders for small synthetic PDFs used by the Phase 1 tests (no sample-specific content)."""

from __future__ import annotations

import io
import math
from pathlib import Path

import numpy as np
import openpyxl
import pymupdf
import zxingcpp
from PIL import Image

BLACK, WHITE, RED = (0, 0, 0), (1, 1, 1), (0.9, 0.1, 0.1)


def save(doc: pymupdf.Document, path: Path) -> Path:
    doc.save(path)
    return path


def plain_text_pdf(path: Path) -> Path:
    doc = pymupdf.open()
    page = doc.new_page(width=400, height=300)
    page.insert_text((40, 60), "Plain heading", fontsize=18)
    page.insert_text((40, 100), "Body text line one\nBody text line two", fontsize=10)
    return save(doc, path)


def layered_pdf(path: Path) -> tuple[Path, dict[str, int]]:
    """Two OCGs with the SAME name, an OCMD, and a Form XObject carrying /OC that wraps a child OCG."""
    doc = pymupdf.open()
    page = doc.new_page(width=400, height=300)
    a = doc.add_ocg("Same")
    b = doc.add_ocg("Same")
    m = doc.set_ocmd(ocgs=[a, b], policy="AnyOn")
    page.insert_text((20, 40), "text on A", fontsize=12, oc=a)
    page.draw_rect((20, 60, 80, 90), color=BLACK, fill=RED, oc=b)
    page.draw_rect((100, 60, 160, 90), color=None, fill=RED, oc=a)
    page.insert_text((20, 130), "text on OCMD", fontsize=12, oc=m)

    src = pymupdf.open()
    sp = src.new_page(width=100, height=50)
    child = src.add_ocg("Child")
    sp.insert_text((5, 20), "nested text", fontsize=10, oc=child)
    sp.draw_rect((5, 30, 40, 45), color=None, fill=BLACK, oc=child)
    parent = doc.add_ocg("Parent")
    page.show_pdf_page(pymupdf.Rect(200, 200, 300, 250), src, 0, oc=parent)
    save(doc, path)
    # show_pdf_page copies the child OCG object but does not declare it in /OCProperties: find it by name
    child_xref = next(
        x
        for x in range(1, pymupdf.open(path).xref_length())
        if pymupdf.open(path).xref_get_key(x, "Name") == ("string", "Child")
    )
    return path, {"a": a, "b": b, "parent": parent, "child": child_xref}


def dieline_pdf(path: Path) -> Path:
    """A straight-tuck carton: glue | back | right | front | left, top and bottom flaps.

    Cut = outer contour + cuts between flaps; Crease = folds. Labels on a dimensions layer.
    """
    doc = pymupdf.open()
    page = doc.new_page(width=340, height=320)
    cut, crease = doc.add_ocg("Cut"), doc.add_ocg("Crease")
    glue, labels = doc.add_ocg("Glue"), doc.add_ocg("Dimensions and text")
    design = doc.add_ocg("Design")
    xs = [20, 120, 170, 270, 320]

    def line(p, q, oc):
        page.draw_line(p, q, color=RED, width=0.5, oc=oc)

    contour = [(0, 105), (20, 100), (20, 50), (320, 50), (320, 300), (20, 300), (20, 250), (0, 245), (0, 105)]
    for p, q in zip(contour, contour[1:], strict=False):
        line(p, q, cut)
    for x in xs[1:-1]:
        line((x, 50), (x, 100), cut)
        line((x, 250), (x, 300), cut)
    for x in xs[:-1]:
        line((x, 100), (x, 250), crease)
    line((20, 100), (320, 100), crease)
    line((20, 250), (320, 250), crease)
    page.draw_rect((4, 120, 16, 230), color=BLACK, width=0.3, oc=glue)

    def label(x, y, text):
        page.insert_text((x, y), text, fontsize=7, color=(0.2, 0.2, 0.8), oc=labels)

    label(40, 180, "Back panel")
    label(125, 180, "Right panel")
    label(190, 180, "Front panel")
    label(180, 192, "Principal Display Panel")
    label(280, 180, "Left panel")
    label(190, 80, "Front panel")  # duplicate label on the top flap
    label(4, 175, "gl1")
    page.insert_text((30, 130), "INGREDIENTS: Water, Salt.", fontsize=6, oc=design)
    page.insert_text((180, 140), "BIG TITLE", fontsize=16, oc=design)
    return save(doc, path)


def visibility_pdf(path: Path) -> Path:
    doc = pymupdf.open()
    page = doc.new_page(width=400, height=300)
    design = doc.add_ocg("Design")
    page.insert_text((20, 40), "HIDDEN TEXT", fontsize=12, color=BLACK, oc=design)
    page.draw_rect((15, 25, 120, 46), color=None, fill=WHITE, oc=design)  # drawn after -> covers
    page.draw_rect((15, 65, 120, 86), color=None, fill=(0.8, 0.8, 1), oc=design)  # drawn before
    page.insert_text((20, 80), "VISIBLE TEXT", fontsize=12, color=BLACK, oc=design)
    page.insert_text((20, 120), "PARTLY COVERED", fontsize=12, color=BLACK, oc=design)
    page.draw_rect((15, 105, 60, 126), color=None, fill=WHITE, oc=design)  # covers the first ~third
    page.insert_text((20, 160), "OUTLINED", fontsize=12, color=RED, oc=design)
    tw = pymupdf.get_text_length("OUTLINED", fontsize=12)
    page.draw_rect((20, 150, 20 + tw, 162), color=None, fill=RED, oc=design)  # same-colour copy on top
    return save(doc, path)


def barcode_png(digits: str = "036000291452") -> bytes:
    arr = np.asarray(zxingcpp.create_barcode(digits, zxingcpp.BarcodeFormat.UPCA).to_image(scale=3))
    padded = np.pad(arr, 30, constant_values=255)
    buf = io.BytesIO()
    Image.fromarray(padded).save(buf, format="PNG")
    return buf.getvalue()


def barcode_pdf(path: Path, with_layer: bool = True, digits: str = "036000291452") -> Path:
    doc = pymupdf.open()
    page = doc.new_page(width=400, height=300)
    rect = pymupdf.Rect(100, 100, 250, 180)
    page.insert_image(rect, stream=barcode_png(digits))
    if with_layer:
        upc = doc.add_ocg("UPC A")
        page.draw_rect(rect, color=(1, 0, 1), width=0.5, oc=upc)
    return save(doc, path)


def spec_xlsx(path: Path, upc: str) -> Path:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws["D12"], ws["E12"] = "UPC / Barcode", upc
    wb.save(path)
    return path


def unknown_layer_pdf(path: Path) -> Path:
    doc = pymupdf.open()
    page = doc.new_page(width=300, height=200)
    weird = doc.add_ocg("Zebra Stuff 42")
    page.insert_text((20, 50), "text on an unknown layer", fontsize=10, oc=weird)
    return save(doc, path)


def rasterized_copy(src: Path, path: Path, dpi: int = 100) -> Path:
    """Copy of a PDF where page 1 is replaced by a picture of itself (no text, no layers, no vectors)."""
    with pymupdf.open(src) as s:
        page = s[0]
        pix = page.get_pixmap(dpi=dpi, alpha=False)
        doc = pymupdf.open()
        out = doc.new_page(width=page.rect.width, height=page.rect.height)
        out.insert_image(out.rect, stream=pix.tobytes("png"))
    return save(doc, path)


def arc_text_page(page: pymupdf.Page, text: str, center=(200, 220), radius=120, fontsize=14) -> None:
    """Place each glyph separately along an arc (like curved Esko headings)."""
    font = pymupdf.Font("helv")
    angle = math.radians(200)
    for ch in text:
        adv = font.text_length(ch, fontsize=fontsize)
        x = center[0] + radius * math.cos(angle)
        y = center[1] + radius * math.sin(angle)
        tangent_deg = math.degrees(angle) + 90
        page.insert_text(
            (x, y), ch, fontsize=fontsize, morph=(pymupdf.Point(x, y), pymupdf.Matrix(-tangent_deg))
        )
        angle += adv / radius


def text_layout_pdf(
    path: Path, items: list[tuple[str, float]], width: float = 400, line_gap: float = 14
) -> Path:
    """One artwork layer, texts stacked vertically: [(text, fontsize), ...]. No dieline (one whole-page panel)."""
    doc = pymupdf.open()
    page = doc.new_page(width=width, height=40 + sum(max(s * 1.6, line_gap) for _, s in items) + 40)
    design = doc.add_ocg("Design")
    y = 40.0
    for text, size in items:
        y += max(size * 1.6, line_gap)
        page.insert_text((20, y), text, fontsize=size, oc=design)
    return save(doc, path)


def spec_fields_xlsx(
    path: Path, fields: dict[str, str], nutrients: list[tuple[str, str, str]] | None = None
) -> Path:
    """Content sheet: section header, a 'Field | English | Notes' table, optional nutrient table (+ formulas)."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Sheet A"
    ws["A1"] = "Legal Name & Ingredient Information"
    ws.merge_cells("A1:C1")
    ws["A2"], ws["B2"], ws["C2"] = "Field", "English (US)", "Notes"
    r = 3
    for label, value in fields.items():
        ws.cell(r, 1, label)
        ws.cell(r, 2, value)
        r += 1
    if nutrients:
        r += 1
        ws.cell(r, 1, "Nutrition Values (per serving, as printed)")
        r += 1
        ws.cell(r, 1, "Nutrient Composition")
        ws.cell(r, 2, "100g")
        ws.cell(r, 4, "200g")
        head = r
        for name, amount, pct in nutrients:
            r += 1
            ws.cell(r, 1, name)
            ws.cell(r, 2, amount)
            ws.cell(r, 3, pct)
            ws.cell(r, 4, f"=B{r}*2")
            ws.cell(r, 5, f"=C{r}")
        assert head
    wb.save(path)
    return path
