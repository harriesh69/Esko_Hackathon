"""Barcode: locate (barcode layer box, else scan the page), render at high DPI, decode with zxing-cpp,
normalize to GTIN / UPC-A, verify the check digit in code, and compare with the content sheet."""

from __future__ import annotations

import re

import numpy as np
import pymupdf
import zxingcpp

from esko_brief.model.pack_model import BarcodeInfo, BBox, Span

PAD_PT = 8.0
SCAN_DPI = 150
DECODE_DPIS = (300, 600)
LINEAR = {"EAN13", "EAN8", "UPCA", "UPCE", "Code128", "Code39", "ITF", "DataBar"}


def digits_only(text: str | None) -> str:
    return re.sub(r"\D", "", text or "")


def gtin_check_digit_ok(digits: str) -> bool:
    """GS1 mod-10 check digit, valid for GTIN-8/12/13/14 (weights 3,1,3,... from the right, excluding the check)."""
    if not digits.isdigit() or len(digits) < 8:
        return False
    body, check = digits[:-1], int(digits[-1])
    total = sum(int(d) * (3 if i % 2 == 0 else 1) for i, d in enumerate(reversed(body)))
    return (10 - total % 10) % 10 == check


def normalize_gtin(symbology: str, text: str) -> tuple[str | None, str | None]:
    """(upc_a 12 digits or None, gtin13 or None). An EAN-13 starting with 0 is a UPC-A."""
    d = digits_only(text)
    if symbology == "UPCA" and len(d) == 12:
        return d, "0" + d
    if symbology == "EAN13" and len(d) == 13:
        return (d[1:] if d.startswith("0") else None), d
    return None, None


def _render(page: pymupdf.Page, rect: pymupdf.Rect, dpi: int) -> np.ndarray:
    pix = page.get_pixmap(dpi=dpi, clip=rect, alpha=False)
    return np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width, pix.n)


def _decode(page: pymupdf.Page, rect: pymupdf.Rect):
    for dpi in DECODE_DPIS:
        for res in zxingcpp.read_barcodes(_render(page, rect, dpi)):
            if res.valid and res.format.name in LINEAR:
                return res, dpi
    return None, None


def _scan_page(page: pymupdf.Page) -> pymupdf.Rect | None:
    """Find a linear barcode anywhere on the page; return its rect in PDF points."""
    img = _render(page, page.rect, SCAN_DPI)
    scale = SCAN_DPI / 72
    for res in zxingcpp.read_barcodes(img):
        if res.format.name not in LINEAR:
            continue
        pos = res.position
        xs = [pos.top_left.x, pos.top_right.x, pos.bottom_left.x, pos.bottom_right.x]
        ys = [pos.top_left.y, pos.top_right.y, pos.bottom_left.y, pos.bottom_right.y]
        r = pymupdf.Rect(min(xs) / scale, min(ys) / scale, max(xs) / scale, max(ys) / scale)
        return r + (-20, -20, 20, 20)  # position covers the bars' scan line only; widen generously
    return None


def printed_digits(spans: list[Span], region: BBox) -> str | None:
    """Human-readable digits printed in/around the barcode box (artwork text), left to right."""
    r = pymupdf.Rect(region) + (-4, -4, 4, 12)
    parts = [
        s
        for s in spans
        if s.layer_role == "artwork"
        and not s.duplicate_of
        and pymupdf.Rect(s.bbox).intersects(r)
        and re.fullmatch(r"[\d\s]+", s.text.strip() or "x")
    ]
    if not parts:
        return None
    return digits_only("".join(s.text for s in sorted(parts, key=lambda s: s.bbox[0])))


def analyze_barcode(
    page: pymupdf.Page, layer_region: BBox | None, spans: list[Span], spec_value: str | None, warn
) -> BarcodeInfo:
    info = BarcodeInfo(spec_value=spec_value)
    if layer_region is not None:
        rect = pymupdf.Rect(layer_region) + (-PAD_PT, -PAD_PT, PAD_PT, PAD_PT)
        info.region_source = "barcode_layer"
    else:
        rect = _scan_page(page)
        info.region_source = "page_scan" if rect is not None else "none"
    if rect is None:
        warn("BARCODE_NOT_FOUND", "no barcode layer and no barcode found by scanning the page", [])
        return info
    rect &= page.rect
    info.found = True
    info.region = tuple(round(v, 2) for v in rect)

    res, dpi = _decode(page, rect)
    if res is None:
        warn("BARCODE_NOT_DECODED", f"barcode region {info.region} could not be decoded", ["barcode"])
    else:
        info.symbology, info.raw_text, info.dpi = res.format.name, res.text, dpi
        info.upc_a, info.gtin13 = normalize_gtin(res.format.name, res.text)
        info.check_digit_ok = gtin_check_digit_ok(digits_only(res.text))
        if not info.check_digit_ok:
            warn("BARCODE_CHECK_DIGIT_INVALID", f"decoded {res.text} fails the GS1 check digit", ["barcode"])

    info.printed_digits = printed_digits(spans, info.region)
    decoded = digits_only(info.raw_text)
    if info.printed_digits is None:
        warn(
            "BARCODE_DIGITS_NOT_TEXT",
            "the human-readable digits under the bars are not live text (likely outlined); not cross-checked",
            ["barcode"],
        )
    if info.printed_digits and decoded and info.printed_digits.lstrip("0") != decoded.lstrip("0"):
        warn(
            "BARCODE_PRINTED_DIGITS_MISMATCH",
            f"digits printed under the bars ({info.printed_digits}) differ from the decoded value ({decoded})",
            ["barcode"],
        )

    if spec_value is None:
        warn("SPEC_UPC_NOT_FOUND", "no UPC / barcode field found in the content sheet to compare with", [])
    elif decoded:
        spec = digits_only(spec_value)
        info.matches_spec = spec.lstrip("0") == decoded.lstrip("0")
        if not info.matches_spec:
            warn(
                "BARCODE_SPEC_MISMATCH",
                f"barcode decodes to {decoded} but the content sheet says {spec_value}",
                ["barcode"],
            )
    return info
