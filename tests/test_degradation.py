"""Graceful degradation: unusual PDFs never raise; they produce a valid PackModel with warnings."""

import pdf_factory as F

from esko_brief.model.pack_model import PackModel
from esko_brief.pipeline.build_pack import build_pack_model


def _roundtrip(model: PackModel) -> PackModel:
    return PackModel.model_validate_json(model.model_dump_json())


def test_plain_pdf_without_layers(tmp_path):
    model, _, _ = build_pack_model(F.plain_text_pdf(tmp_path / "plain.pdf"))
    _roundtrip(model)
    codes = model.warning_codes()
    assert {"NO_LAYERS", "NO_DIELINE"} <= codes
    assert "STAGE_FAILED" not in codes
    texts = [b.text for b in model.blocks]
    assert "Plain heading" in texts
    assert any("Body text line one" in t for t in texts)
    assert all(b.layer_role == "artwork" for b in model.blocks)


def test_rasterized_sample_has_no_text_layer(tmp_path, artwork_path):
    model, _, _ = build_pack_model(F.rasterized_copy(artwork_path, tmp_path / "raster.pdf"))
    _roundtrip(model)
    codes = model.warning_codes()
    assert {"NO_TEXT_LAYER_NEEDS_OCR", "NO_LAYERS", "NO_DIELINE"} <= codes
    assert "STAGE_FAILED" not in codes
    assert model.blocks == []
    assert len(model.panels) == 1


def test_unknown_layer_names(tmp_path):
    model, _, _ = build_pack_model(F.unknown_layer_pdf(tmp_path / "unknown.pdf"))
    _roundtrip(model)
    assert "UNKNOWN_LAYER_ROLE" in model.warning_codes()
    assert "STAGE_FAILED" not in model.warning_codes()


def test_a_failing_stage_is_reported_not_raised(tmp_path, monkeypatch):
    from esko_brief.extract import panels

    def boom(*a, **k):
        raise RuntimeError("synthetic failure")

    monkeypatch.setattr(panels, "build_faces", boom)
    model, _, _ = build_pack_model(F.dieline_pdf(tmp_path / "carton.pdf"))
    assert "STAGE_FAILED" in model.warning_codes()
    assert model.panels and model.panels[0].role == "whole_page"
    assert model.blocks  # later stages still ran


def test_ocr_hook_is_not_implemented():
    import pymupdf
    import pytest

    from esko_brief.extract.ocr import ocr_page

    with pytest.raises(NotImplementedError):
        ocr_page(pymupdf.open().new_page())
