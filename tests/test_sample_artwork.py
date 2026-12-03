"""Phase 1 on the real sample. The ONLY test module allowed to contain sample-specific facts."""

import re
import time

import pytest

from esko_brief.pipeline.build_pack import build_pack_model
from esko_brief.pipeline.classify import classify

# Counts proven during Phase 1 exploration: innermost OCG xref -> (drawings, spans)
EXPECTED_CONTENT = {
    54: (306, 372),  # DESIGN
    38: (51, 0),  # Cut
    68: (19, 0),  # Crease
    90: (1, 0),  # Other
    110: (102, 39),  # Dimensions and text (the only one of five with content)
    136: (4, 0),  # Glue
    153: (46, 0),  # Artwork panel
    171: (8, 0),  # Inkfree artwork panel
    189: (11, 0),  # Coating
    208: (20, 0),  # Bleed
    225: (1, 0),  # UPC A
    237: (1, 0),  # Glue Code
}


@pytest.fixture(scope="module")
def sample(artwork_path, spec_path):
    model, debug, ctx = build_pack_model(artwork_path, spec_path)
    return model


def _norm(t: str) -> str:
    return re.sub(r"\s+", " ", t).strip()


def _block(model, pattern):
    hits = [b for b in model.blocks if re.search(pattern, _norm(b.text))]
    assert hits, f"no block matches {pattern!r}"
    return hits[0]


def _panel_name(model, block):
    return model.panel(block.panel_id).name


def test_no_failures_or_disagreements(sample):
    codes = sample.warning_codes()
    assert not codes & {"STAGE_FAILED", "ATTRIBUTION_MISMATCH", "AMBIGUOUS_ITEM_KEY", "UNKNOWN_LAYER_ROLE"}


def test_per_ocg_counts_by_xref(sample):
    by_xref = {o.xref: o for o in sample.ocgs}
    assert len(by_xref) == 33
    assert len({o.name for o in sample.ocgs}) == 20
    for xref, (draw, spans) in EXPECTED_CONTENT.items():
        o = by_xref[xref]
        assert (o.drawings, o.spans) == (draw, spans), o.name
        assert o.walk_paint_ops == draw and o.attribution_ok
    empty = [o for o in sample.ocgs if o.xref not in EXPECTED_CONTENT]
    assert len(empty) == 21
    assert all(o.drawings == o.spans == o.images == 0 for o in empty)
    assert by_xref[82].nested_items > 0  # the ARD group wraps all dieline content
    # every duplicate-named OCG: exactly one copy carries content
    for name in ("Dimensions and text", "Cut", "Crease", "Glue", "Other"):
        copies = [o for o in sample.ocgs if o.name == name]
        assert len(copies) >= 2
        assert sum(1 for o in copies if o.drawings or o.spans) == 1, name


def test_layer_roles(sample):
    roles = {o.xref: o.role for o in sample.ocgs}
    assert roles[54] == "artwork" and roles[38] == "cut" and roles[68] == "crease"
    assert roles[225] == "barcode_area" and roles[110] == "structural"
    dieline_texts = {_norm(b.text) for b in sample.blocks if b.layer_role != "artwork"}
    assert {"Front panel", "Principal Display Panel", "Art orientation", "Copy free", "gl1"} <= dieline_texts
    art_texts = {_norm(b.text) for b in sample.blocks if b.layer_role == "artwork"}
    assert not art_texts & {"Front panel", "Back panel", "Left panel", "Right panel", "Art orientation"}


def test_panels(sample):
    names = [p.name for p in sample.panels]
    for n in (
        "Back panel",
        "Right panel",
        "Front panel",
        "Left panel",
        "Glue flap",
        "Top panel above Front panel",
    ):
        assert n in names
    pdp = [p for p in sample.panels if p.is_pdp]
    assert [p.name for p in pdp] == ["Front panel"]


def test_text_lands_on_the_right_panels(sample):
    assert _panel_name(sample, _block(sample, r"^Nutrition Facts")) == "Left panel"
    assert _panel_name(sample, _block(sample, r"^HIGH-GRAIN$")) == "Top panel above Front panel"
    assert _panel_name(sample, _block(sample, r"^NO ADDED SUGAR$")) == "Top flap above Back panel"
    assert _panel_name(sample, _block(sample, r"^INGREDIENTS:")) == "Back panel"
    assert _panel_name(sample, _block(sample, r"^480g$")) == "Back panel"
    front = [
        _norm(b.text)
        for b in sample.blocks
        if b.layer_role == "artwork" and _panel_name(sample, b) == "Front panel"
    ]
    assert "GRANOLA" in front and "PACKED WITH GOODNESS" in front


def test_text_reassembly(sample):
    assert (
        _norm(_block(sample, r"^Start tapping").text) == "Start tapping, swishing & shaking your tail fins!"
    )
    ing = _norm(_block(sample, r"^INGREDIENTS:").text)
    assert "Honey (1%)" in ing and ing.endswith("Natural Flavoring.")
    assert _norm(_block(sample, r"^DIETARY").text) == "DIETARY INFORMATION: Suitable for Vegans."
    assert _block(sample, r"^PACKAGING POWERED BY$")


def test_hidden_eu_table(sample):
    for pat in (r"^Typical Values per 100g$", r"^NUTRITION FACTS$", r"^Energy 1868kJ/445kcal"):
        b = _block(sample, pat)
        assert b.visibility == "hidden" and not b.visible, pat
    assert _block(sample, r"^Nutrition Facts").visibility == "visible"
    assert "HIDDEN_TEXT" in sample.warning_codes()


def test_render_check(sample):
    assert "RENDER_CHECK_FAILED" not in sample.warning_codes()
    for pat in (r"^Typical Values per 100g$", r"^NUTRITION FACTS$", r"^Energy 1868kJ/445kcal"):
        assert _block(sample, pat).render_check == "confirmed", pat
    front = [
        b
        for b in sample.blocks
        if _norm(b.text) == "PACKED WITH GOODNESS" and _panel_name(sample, b) == "Front panel"
    ]
    assert len(front) == 1
    assert front[0].visibility == "covered_by_outline_copy" and front[0].visible
    assert front[0].geometric_visibility == "visible" and front[0].render_check == "disagrees"
    pack = _block(sample, r"^PACKAGING POWERED BY$")
    assert pack.visibility == "visible"
    copy_rows = [r for r in sample.render_checks if r.block_id.startswith(f"{pack.id} copy")]
    assert [r.final for r in copy_rows] == ["covered_by_outline_copy"]


def test_barcode_matches_spec(sample):
    bc = sample.barcode
    assert bc.region_source == "barcode_layer"
    assert bc.upc_a == "120000000036" and bc.check_digit_ok
    assert bc.matches_spec is True


def test_cached_path_is_fast(artwork_path, spec_path):
    classify(artwork_path, spec_path)  # primes the pack cache if needed
    t0 = time.perf_counter()
    r = classify(artwork_path, spec_path)
    assert time.perf_counter() - t0 < 1
    assert r.cache_hit


@pytest.mark.slow
def test_uncached_path_is_fast_enough(artwork_path, spec_path):
    t0 = time.perf_counter()
    classify(artwork_path, spec_path, use_cache=False)
    assert time.perf_counter() - t0 < 20
