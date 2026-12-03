"""Carton page with a numbered box for every brief row that points at an element."""

from __future__ import annotations

import io

import pymupdf
from PIL import Image, ImageDraw, ImageFont

from esko_brief.export.boxes import targets
from esko_brief.export.common import COLOURS
from esko_brief.model.elements import LogicalElement
from esko_brief.pipeline.impact_engine import BriefRow

ZOOM = 1.6


def page_png(page: pymupdf.Page, zoom: float = ZOOM) -> bytes:
    return page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False).tobytes("png")


def boxes(
    rows: list[BriefRow], elements: list[LogicalElement], page: pymupdf.Page | None = None
) -> list[tuple[int, str, tuple, bool]]:
    """(row number, confidence, bbox, visible) for each element of each row that is not rejected."""
    return [(r.n, r.confidence, box, e.visible) for r, e, box, _ in targets(rows, elements, page)]


def _dashed(draw: ImageDraw.ImageDraw, box: tuple, colour: tuple, width: int, dash: int = 14) -> None:
    x0, y0, x1, y1 = box
    for x in range(int(x0), int(x1), dash * 2):
        for y in (y0, y1):
            draw.line([(x, y), (min(x + dash, x1), y)], fill=colour, width=width)
    for y in range(int(y0), int(y1), dash * 2):
        for x in (x0, x1):
            draw.line([(x, y), (x, min(y + dash, y1))], fill=colour, width=width)


def annotate(png: bytes, marks: list, selected: int | None = None, zoom: float = ZOOM) -> Image.Image:
    img = Image.open(io.BytesIO(png)).convert("RGB")
    draw = ImageDraw.Draw(img)
    radius = round(18 * zoom)
    font = ImageFont.load_default(size=round(21 * zoom))
    taken: list[tuple[float, float]] = []
    # the selected row is drawn last, on top
    for n, confidence, bbox, visible in sorted(marks, key=lambda m: m[0] == selected):
        colour = COLOURS[confidence]
        box = tuple(v * zoom for v in bbox)
        width = round((8 if n == selected else 3) * zoom)
        if visible:
            draw.rectangle(box, outline=colour, width=width)
        else:
            _dashed(draw, box, colour, width)
        x = min(max(box[0], radius), img.width - radius)
        y = min(max(box[1], radius), img.height - radius)
        while any(abs(x - a) < 2 * radius and abs(y - b) < 2 * radius for a, b in taken):
            x += 2 * radius
        taken.append((x, y))
        draw.ellipse((x - radius, y - radius, x + radius, y + radius), fill=colour, outline="white", width=2)
        draw.text((x, y), str(n), fill="white", font=font, anchor="mm")
    return img
