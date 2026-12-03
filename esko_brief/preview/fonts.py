"""The type style of a region of the artwork: font, size, colour, alignment, leading.

Based on Harriesh's phase-8 add-on. The pack's own embedded font is used when it can be loaded and has every
glyph the new text needs; otherwise the closest built-in font, and the reason is reported.
"""

from __future__ import annotations

import re
from collections import Counter
from typing import Literal

import pymupdf
from pydantic import BaseModel, Field

SUBSET_PREFIX = re.compile(r"^[A-Z]{6}\+")
FLAG_ITALIC, FLAG_SERIF, FLAG_MONO, FLAG_BOLD = 1 << 1, 1 << 2, 1 << 3, 1 << 4

Align = Literal["left", "center", "right", "justify"]
BUILT_IN_NAMES = {
    "helv": "Helvetica", "heit": "Helvetica Oblique", "hebo": "Helvetica Bold", "hebi": "Helvetica Bold Oblique",
    "tiro": "Times", "tiit": "Times Italic", "tibo": "Times Bold", "tibi": "Times Bold Italic",
    "cour": "Courier", "coit": "Courier Oblique", "cobo": "Courier Bold", "cobi": "Courier Bold Oblique",
}  # fmt: skip


class SpanStyle(BaseModel):
    font_name: str
    clean_font_name: str
    font_size: float
    color_rgb: tuple[float, float, float]
    is_bold: bool = False
    embedded_font_xref: int | None = None
    font_fallback: bool = True
    fallback_font_name: str = "helv"
    fallback_reason: str | None = None
    alignment: Align = "left"
    line_height_ratio: float = Field(default=1.2, ge=0.8, le=3.0)

    @property
    def font_label(self) -> str:
        return (
            BUILT_IN_NAMES.get(self.fallback_font_name, self.fallback_font_name)
            if self.font_fallback
            else (self.clean_font_name)
        )


def _rgb(color: int) -> tuple[float, float, float]:
    return ((color >> 16) & 255) / 255, ((color >> 8) & 255) / 255, (color & 255) / 255


def _fallback(name: str, flags: int) -> str:
    """The closest of PyMuPDF's built-in fonts."""
    low = name.lower()
    bold = bool(flags & FLAG_BOLD) or any(k in low for k in ("bold", "heavy", "black", "semi", "demi"))
    italic = bool(flags & FLAG_ITALIC) or any(k in low for k in ("italic", "oblique"))
    if bool(flags & FLAG_MONO) or any(k in low for k in ("mono", "courier")):
        family = ("cour", "coit", "cobo", "cobi")
    elif any(k in low for k in ("times", "serif", "garamond", "georgia")):
        family = ("tiro", "tiit", "tibo", "tibi")
    else:
        family = ("helv", "heit", "hebo", "hebi")
    return family[2 * bold + italic]


def _alignment(lines: list[tuple[float, float, float, float]], area: pymupdf.Rect) -> Align:
    if len(lines) < 2:
        return "left"
    lefts = [b[0] for b in lines]
    rights = [b[2] for b in lines[:-1]]  # the last line of a justified paragraph is short
    centres = [abs((b[0] + b[2]) / 2 - (area.x0 + area.x1) / 2) for b in lines]
    left_spread, right_spread = max(lefts) - min(lefts), max(rights) - min(rights)
    if len(lines) >= 3 and left_spread < 2.0 and right_spread < 2.5:
        return "justify"
    if sum(centres) / len(centres) < 3.5 and left_spread > 4.0:
        return "center"
    if right_spread < 3.0 and left_spread > 6.0:
        return "right"
    return "left"


def _leading(origins_y: list[float], size: float) -> float:
    ys = sorted({round(y, 2) for y in origins_y})
    gaps = [b - a for a, b in zip(ys, ys[1:], strict=False) if b - a > size * 0.6]
    if not gaps or size <= 0:
        return 1.2
    return round(max(0.95, min(2.2, sorted(gaps)[len(gaps) // 2] / size)), 3)


def _font_xref(page: pymupdf.Page, name: str) -> int | None:
    clean = SUBSET_PREFIX.sub("", name)
    for xref, _ext, _type, basefont, *_ in page.get_fonts(full=True):
        if basefont == name or SUBSET_PREFIX.sub("", basefont) == clean:
            return xref
    return None


def embedded_font(doc: pymupdf.Document, xref: int | None) -> bytes | None:
    if xref is None:
        return None
    try:
        _name, ext, _type, content = doc.extract_font(xref)
    except Exception:  # noqa: BLE001 - a damaged or unusual font is simply not used
        return None
    return content if content and ext not in ("n/a", "") else None


def _usable(doc: pymupdf.Document, xref: int | None, text: str) -> str | None:
    """Why the embedded font cannot set `text`, or None when it can."""
    content = embedded_font(doc, xref)
    if content is None:
        return "the font is not embedded in the PDF"
    try:
        font = pymupdf.Font(fontbuffer=content)
    except Exception:  # noqa: BLE001
        return "the embedded font cannot be loaded"
    missing = sorted({ch for ch in text if not ch.isspace() and not font.has_glyph(ord(ch))})
    if missing:
        return f"the pack's embedded font lacks the characters {''.join(missing[:10])!r}"
    return None


def region_style(page: pymupdf.Page, bbox, new_text: str = "") -> SpanStyle:
    """The dominant style of the text inside bbox (weighted by characters)."""
    area = pymupdf.Rect(bbox)
    votes: Counter = Counter()
    lines, origins = [], []
    for block in page.get_text("dict", clip=area, flags=pymupdf.TEXTFLAGS_TEXT)["blocks"]:
        for line in block.get("lines", []):
            if not pymupdf.Rect(line["bbox"]).intersects(area):
                continue
            lines.append(tuple(line["bbox"]))
            for span in line["spans"]:
                text = span["text"].strip()
                if text:
                    votes[(span["font"], round(span["size"], 2), span["color"], span["flags"])] += len(text)
                    origins.append(span["origin"][1])
    if not votes:
        return SpanStyle(
            font_name="Helvetica", clean_font_name="Helvetica", font_size=10.0, color_rgb=(0, 0, 0),
            fallback_reason="no live text in this area (outlined or image text)",
        )  # fmt: skip
    (name, size, color, flags), _ = votes.most_common(1)[0]
    xref = _font_xref(page, name)
    problem = _usable(page.parent, xref, new_text)
    lines.sort(key=lambda b: (round(b[1]), b[0]))
    return SpanStyle(
        font_name=name,
        clean_font_name=SUBSET_PREFIX.sub("", name),
        font_size=size,
        color_rgb=_rgb(color),
        is_bold=bool(flags & FLAG_BOLD),
        embedded_font_xref=xref,
        font_fallback=problem is not None,
        fallback_font_name=_fallback(name, flags),
        fallback_reason=problem,
        alignment=_alignment(lines, area),
        line_height_ratio=_leading(origins, size),
    )


def measuring_font(page: pymupdf.Page, style: SpanStyle) -> pymupdf.Font:
    if not style.font_fallback:
        content = embedded_font(page.parent, style.embedded_font_xref)
        if content:
            return pymupdf.Font(fontbuffer=content)
    return pymupdf.Font(style.fallback_font_name)
