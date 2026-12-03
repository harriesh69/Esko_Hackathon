"""Does the new text fit the old text's space, with the pack's own font metrics?

Based on Harriesh's phase-8 add-on. Text is never shrunk below the legibility floor in rules/legibility.yaml:
when it only fits smaller than that, the result is OVERFLOW and says how much room is missing.
"""

from __future__ import annotations

import math
from typing import Literal

import pymupdf
from pydantic import BaseModel

from esko_brief.preview.fonts import SpanStyle, measuring_font, region_style
from esko_brief.rules_loader import load_rules

PT_PER_SQ_IN = 72 * 72


class CopyFit(BaseModel):
    status: Literal["FITS", "FITS_SMALLER", "OVERFLOW"]
    original_size: float
    size: float  # the size the preview uses
    box: tuple[float, float]  # width, height in pt
    lines_available: int
    lines_needed: int  # at `size`
    min_legible: float
    rule_ref: str | None = None
    rule_verified: bool = False
    font: str
    font_fallback: bool
    fallback_reason: str | None = None
    extra_height: float = 0.0  # pt missing at `size`

    def summary(self) -> str:
        font = f"{self.font}" + (
            f" (stand-in: {self.fallback_reason})" if self.font_fallback else ", the pack's font"
        )
        rule = f"{self.rule_ref}, unverified" if self.rule_ref and not self.rule_verified else self.rule_ref
        floor = f"{self.min_legible:g} pt" + (f" ({rule})" if rule else "")
        if self.status == "FITS":
            return f"fits at the original {self.original_size:g} pt in {font}"
        if self.status == "FITS_SMALLER":
            return (
                f"fits only at {self.size:g} pt instead of {self.original_size:g} pt; floor {floor}; {font}"
            )
        if self.extra_height < 1:
            return f"does not fit: a word is wider than the space even at {floor}; {font}"
        return (
            f"does not fit: at the floor of {floor} it needs {self.lines_needed} lines where "
            f"{self.lines_available} fit ({self.extra_height:.0f} pt more height); {font}"
        )


def min_legible(kind: str | None, pdp_area_pt2: float | None = None) -> tuple[float, str | None, bool]:
    data = load_rules("legibility.yaml")
    if kind == "net_qty" and pdp_area_pt2:
        cfg = data["net_qty_by_pdp_sq_in"]
        area = pdp_area_pt2 / PT_PER_SQ_IN
        for tier in cfg["tiers"]:
            if tier["max_pdp_sq_in"] is None or area <= tier["max_pdp_sq_in"]:
                return float(tier["min_font_pt"]), cfg["rule_ref"], bool(cfg["verified"])
    rule = data["element_rules"].get(kind or "")
    if rule:
        return float(rule["min_font_pt"]), rule.get("rule_ref"), bool(rule.get("verified"))
    return float(data["default_min_font_pt"]), None, False


def wrap(text: str, font: pymupdf.Font, size: float, width: float) -> list[str]:
    lines = []
    for paragraph in text.splitlines() or [""]:
        words = paragraph.split()
        if not words:
            lines.append("")
            continue
        line = words[0]
        for word in words[1:]:
            if font.text_length(f"{line} {word}", fontsize=size) <= width:
                line = f"{line} {word}"
            else:
                lines.append(line)
                line = word
        lines.append(line)
    return lines


def layout(text: str, font: pymupdf.Font, size: float, box: pymupdf.Rect, leading: float):
    """(fits, lines needed, lines available, height needed)."""
    lines = wrap(text, font, size, box.width)
    step = size * leading
    needed = size + max(0, len(lines) - 1) * step
    available = max(1, math.floor((box.height - size) / step) + 1) if box.height >= size else 0
    widest = max((font.text_length(line, fontsize=size) for line in lines), default=0.0)
    return needed <= box.height + 0.5 and widest <= box.width + 0.5, len(lines), available, needed


def check(
    page: pymupdf.Page,
    bbox,
    new_text: str,
    kind: str | None = None,
    style: SpanStyle | None = None,
    pdp_area_pt2: float | None = None,
) -> CopyFit:
    style = style or region_style(page, bbox, new_text)
    font = measuring_font(page, style)
    box = pymupdf.Rect(bbox)
    floor, rule_ref, verified = min_legible(kind, pdp_area_pt2)
    base = {
        "original_size": style.font_size, "box": (round(box.width, 1), round(box.height, 1)),
        "min_legible": floor, "rule_ref": rule_ref, "rule_verified": verified, "font": style.font_label,
        "font_fallback": style.font_fallback, "fallback_reason": style.fallback_reason,
    }  # fmt: skip
    fits, needed, available, _ = layout(new_text, font, style.font_size, box, style.line_height_ratio)
    if fits:
        return CopyFit(
            status="FITS", size=style.font_size, lines_available=available, lines_needed=needed, **base
        )
    lo, hi, best = min(floor, style.font_size), style.font_size, None
    for _ in range(18):  # the largest size between the floor and the original that fits
        mid = (lo + hi) / 2
        if layout(new_text, font, mid, box, style.line_height_ratio)[0]:
            best, lo = mid, mid
        else:
            hi = mid
    if best is not None and best >= floor - 0.05:
        size = round(best, 1)
        _, needed, available, _ = layout(new_text, font, size, box, style.line_height_ratio)
        return CopyFit(
            status="FITS_SMALLER", size=size, lines_available=available, lines_needed=needed, **base
        )
    size = min(floor, style.font_size)
    _, needed, available, height = layout(new_text, font, size, box, style.line_height_ratio)
    return CopyFit(
        status="OVERFLOW", size=size, lines_available=available, lines_needed=needed,
        extra_height=max(0.0, height - box.height), **base,
    )  # fmt: skip
