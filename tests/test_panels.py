"""Panels from cut/crease geometry, named from dieline labels (synthetic carton)."""

import pdf_factory as F

from esko_brief.extract.panels import classify_dieline_text
from esko_brief.pipeline.build_pack import build_pack_model


def test_carton_faces_are_named(tmp_path):
    model, _, _ = build_pack_model(F.dieline_pdf(tmp_path / "carton.pdf"))
    names = {p.name: p for p in model.panels}
    assert len(model.panels) == 13
    for n in ("Back panel", "Right panel", "Front panel", "Left panel", "Glue flap"):
        assert n in names
    assert names["Front panel"].is_pdp
    assert sum(p.is_pdp for p in model.panels) == 1
    assert names["Glue flap"].role == "glue"
    # the duplicate "Front panel" label on the top flap gets a positional name, with a warning
    assert "Top panel above Front panel" in names
    assert "DUPLICATE_PANEL_LABEL" in model.warning_codes()
    assert "Top flap above Back panel" in names
    assert "Bottom flap below Left panel" in names
    assert "NO_DIELINE" not in model.warning_codes()


def test_artwork_is_assigned_to_its_panel(tmp_path):
    model, _, _ = build_pack_model(F.dieline_pdf(tmp_path / "carton.pdf"))
    panel = {b.text: model.panel(b.panel_id).name for b in model.blocks if b.layer_role == "artwork"}
    assert panel["INGREDIENTS: Water, Salt."] == "Back panel"
    assert panel["BIG TITLE"] == "Front panel"
    # dieline labels are structural, never artwork
    assert all(b.layer_role != "artwork" for b in model.blocks if b.text.endswith("panel"))


def test_no_dieline_gives_one_whole_page_panel(tmp_path):
    model, _, _ = build_pack_model(F.plain_text_pdf(tmp_path / "plain.pdf"))
    assert len(model.panels) == 1 and model.panels[0].role == "whole_page"
    assert "NO_DIELINE" in model.warning_codes()


def test_dieline_label_patterns():
    assert classify_dieline_text("Front panel") == ("panel_name", "front")
    assert classify_dieline_text("Principal  Display Panel") == ("pdp", None)
    assert classify_dieline_text("Art orientation")[0] == "orientation"
    assert classify_dieline_text("gl1")[0] == "glue_code"
    assert classify_dieline_text("Copy free")[0] == "copy_free"
    assert classify_dieline_text("79.5")[0] == "dimension"
    assert classify_dieline_text("Ingredients") == (None, None)
