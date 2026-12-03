"""Geometric visibility (draw order + coverage) on a synthetic page."""

import pdf_factory as F

from esko_brief.extract.visibility import aggregate
from esko_brief.pipeline.build_pack import build_pack_model


def _status(tmp_path):
    model, _, _ = build_pack_model(F.visibility_pdf(tmp_path / "vis.pdf"))
    return model, {b.text: b for b in model.blocks}


def test_text_under_later_opaque_fill_is_hidden(tmp_path):
    model, blocks = _status(tmp_path)
    b = blocks["HIDDEN TEXT"]
    assert b.visibility == "hidden" and not b.visible
    assert b.coverage >= 0.9 and b.occluded_by
    assert "HIDDEN_TEXT" in model.warning_codes()


def test_text_over_earlier_fill_is_visible(tmp_path):
    _, blocks = _status(tmp_path)
    assert blocks["VISIBLE TEXT"].visibility == "visible"


def test_partly_covered_text(tmp_path):
    _, blocks = _status(tmp_path)
    b = blocks["PARTLY COVERED"]
    assert b.visibility == "partially_hidden" and b.visible
    assert 0.05 <= b.coverage < 0.9


def test_same_colour_glyph_sized_cover_is_an_outline_copy(tmp_path):
    model, blocks = _status(tmp_path)
    b = blocks["OUTLINED"]
    assert b.visibility == "covered_by_outline_copy" and b.visible
    assert "OUTLINE_COPY" in model.warning_codes()


def test_aggregate():
    assert aggregate([]) == "visible"
    assert aggregate(["hidden", "hidden"]) == "hidden"
    assert aggregate(["hidden", "visible"]) == "partially_hidden"
    assert aggregate(["covered_by_outline_copy", "visible"]) == "covered_by_outline_copy"
