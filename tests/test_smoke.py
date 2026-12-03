"""Smoke test: the sample inputs load with the libraries we depend on."""

from collections import Counter

import openpyxl
import pymupdf


def test_artwork_loads_with_layers(artwork_path):
    with pymupdf.open(artwork_path) as doc:
        assert doc.page_count == 1
        ocgs = doc.get_ocgs()
        assert ocgs, "expected optional content groups (layers)"

        page = doc[0]
        spans = page.get_texttrace()
        assert spans, "expected text spans"
        assert all("layer" in s for s in spans), "PyMuPDF must expose the layer of each span"
        drawings = page.get_drawings()
        assert drawings, "expected vector drawings"

        names = sorted({o["name"] for o in ocgs.values()})
        per_layer = Counter(s["layer"] for s in spans)
        print(
            f"\n[artwork] {page.rect.width:.0f}x{page.rect.height:.0f} pt, "
            f"{len(ocgs)} OCGs / {len(names)} distinct names, {len(spans)} spans, "
            f"{len(drawings)} drawings; spans per layer: {dict(per_layer)}"
        )


def test_spec_loads(spec_path):
    wb = openpyxl.load_workbook(spec_path)
    assert len(wb.worksheets) >= 1
    ws = wb.worksheets[0]
    non_empty_rows = sum(1 for row in ws.iter_rows(values_only=True) if any(v is not None for v in row))
    assert non_empty_rows >= 20
    print(f"\n[spec] sheet '{ws.title}' {ws.dimensions}, {non_empty_rows} non-empty rows")


def test_email_loads(email_path):
    text = email_path.read_text(encoding="utf-8").strip()
    assert text
    print(f"\n[email] {len(text)} chars, {len(text.split())} words")
