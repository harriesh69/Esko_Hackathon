"""Box precision on the sample artwork. No model: the rows are written by hand."""

import pymupdf

from esko_brief.export.boxes import targets
from esko_brief.pipeline.classify import classify
from esko_brief.pipeline.impact_engine import BriefRow


def row(n, current, element):
    return BriefRow(n=n, key=str(n), element="x", current=current, new="y", location="", reason="",
                    source="", confidence="CERTAIN", element_ids=[element.id])  # fmt: skip


def test_boxes_narrow_to_the_current_value(artwork_path, spec_path):
    result = classify(artwork_path, spec_path, llm=None)
    elements = result.elements.elements
    ingredients = next(e for e in elements if e.kind == "ingredients" and e.visible)
    nutrition = next(e for e in elements if e.kind == "nutrition_panel_us")
    rows = [
        row(3, "8", nutrition),
        row(10, "current panel values", nutrition),
        row(11, "Honey (1%)", ingredients),
    ]
    with pymupdf.open(artwork_path) as doc:
        page = doc[0]
        three, ten, eleven = (box for _, _, box, _ in targets(rows, elements, page))
        text = " ".join(page.get_textbox(pymupdf.Rect(eleven)).split())
    assert "Honey" in text and "(1%)" in text
    assert pymupdf.Rect(eleven).get_area() < pymupdf.Rect(ingredients.union_bbox).get_area()
    assert three != ten and ten == nutrition.union_bbox
