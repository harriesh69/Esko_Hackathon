"""Step B: render confirmation of visibility (synthetic pages, no sample facts)."""

import pdf_factory as F
import pymupdf

from esko_brief.extract import visibility_render
from esko_brief.pipeline.build_pack import build_pack_model


def _by_text(model):
    return {b.text: b for b in model.blocks}


def test_hidden_text_is_confirmed_by_rendering(tmp_path):
    model, _, _ = build_pack_model(F.visibility_pdf(tmp_path / "vis.pdf"))
    b = _by_text(model)["HIDDEN TEXT"]
    assert b.visibility == "hidden" and b.render_check == "confirmed"
    assert b.render_visible_fraction == 0.0
    assert _by_text(model)["OUTLINED"].render_check == "confirmed"
    row = next(r for r in model.render_checks if r.block_id == b.id)
    assert row.geometric == row.final == "hidden"


def test_text_covered_by_a_later_copy_of_itself(tmp_path):
    """Geometry sees no opaque fill, but the same text drawn again on top hides the first draw."""
    doc = pymupdf.open()
    page = doc.new_page(width=300, height=200)
    design = doc.add_ocg("Design")
    page.insert_text((20, 50), "COPY ME", fontsize=14, color=(0, 0, 0), oc=design)
    page.insert_text((20, 50), "COPY ME", fontsize=14, color=(0, 0, 0), render_mode=2, oc=design)
    page.insert_text((20, 100), "ALONE", fontsize=14, color=(0, 0, 0), oc=design)
    path = tmp_path / "copy.pdf"
    doc.save(path)

    model, _, _ = build_pack_model(path)
    blocks = _by_text(model)
    b = blocks["COPY ME"]
    assert b.geometric_visibility == "visible"
    assert b.visibility == "covered_by_outline_copy" and b.visible
    assert b.render_check == "disagrees"
    assert "RENDER_OVERRIDES_GEOMETRY" in model.warning_codes()
    assert blocks["ALONE"].render_check == "not_checked"  # not a candidate in the default run

    full, _, _ = build_pack_model(path, full_visibility=True)
    alone = _by_text(full)["ALONE"]
    assert alone.render_check == "confirmed" and alone.render_visible_fraction == 1.0


def test_step_b_failure_falls_back_to_geometry(tmp_path, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("synthetic render failure")

    monkeypatch.setattr(visibility_render, "_render_confirm", boom)
    model, _, _ = build_pack_model(F.visibility_pdf(tmp_path / "vis.pdf"))
    assert "RENDER_CHECK_FAILED" in model.warning_codes()
    assert "STAGE_FAILED" not in model.warning_codes()
    b = _by_text(model)["HIDDEN TEXT"]
    assert b.visibility == "hidden" and b.render_check == "not_checked"
    assert model.render_checks == []


def test_render_check_can_be_switched_off(tmp_path):
    model, _, _ = build_pack_model(F.visibility_pdf(tmp_path / "vis.pdf"), render_check=False)
    assert all(b.render_check == "not_checked" for b in model.blocks)
    assert "seconds_render_check" not in model.stats
