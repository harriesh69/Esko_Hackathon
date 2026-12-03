"""Layer attribution by OCG xref (synthetic PDFs, no sample facts)."""

import pdf_factory as F
import pymupdf

from esko_brief.extract import pdf_layers as L
from esko_brief.pipeline.build_pack import build_pack_model


def _attr(path):
    raw = path.read_bytes()
    pdf = L.open_pikepdf(raw)
    doc = pymupdf.open("pdf", raw)
    ocgs = L.list_ocgs(doc, pdf)
    walk = L.walk_oc_sections(pdf)
    extra = L.undeclared_ocgs(ocgs, walk)
    raw = L.declare_ocgs(raw, [o["xref"] for o in extra])
    ocgs += extra
    return ocgs, walk, L.attribute_items(raw, walk, [o["xref"] for o in ocgs])


def test_same_name_ocgs_are_told_apart_by_xref(tmp_path):
    path, x = F.layered_pdf(tmp_path / "layered.pdf")
    ocgs, walk, attr = _attr(path)
    names = [o["name"] for o in ocgs]
    assert names.count("Same") == 2

    text = {L.span_text(s).strip(): c for s, c in zip(attr.items.spans, attr.span_chains, strict=True)}
    assert text["text on A"] == [x["a"]]
    # OCMD (AnyOn of A and B) expands to both member OCGs
    assert set(text["text on OCMD"]) == {x["a"], x["b"]}

    by_fill_pos = {
        round(d["rect"].x0): c for d, c in zip(attr.items.drawings, attr.drawing_chains, strict=True)
    }
    assert by_fill_pos[20] == [x["b"]]  # same name "Same", but the other xref
    assert by_fill_pos[100] == [x["a"]]


def test_nested_form_xobject_oc_gives_outer_to_inner_chain(tmp_path):
    path, x = F.layered_pdf(tmp_path / "layered.pdf")
    _, walk, attr = _attr(path)
    text = {L.span_text(s).strip(): c for s, c in zip(attr.items.spans, attr.span_chains, strict=True)}
    assert text["nested text"] == [x["parent"], x["child"]]
    assert (x["parent"], x["child"]) in walk.chains


def test_walk_and_toggle_agree_per_xref(tmp_path):
    path, _ = F.layered_pdf(tmp_path / "layered.pdf")
    model, _, _ = build_pack_model(path)
    assert "ATTRIBUTION_MISMATCH" not in model.warning_codes()
    assert "OCG_NOT_DECLARED" in model.warning_codes()  # the nested child OCG is not in /OCProperties
    assert all(o.attribution_ok for o in model.ocgs)
    with_content = [o for o in model.ocgs if o.drawings or o.spans]
    assert with_content
    for o in with_content:
        assert o.drawings == o.walk_paint_ops


def test_role_rules_and_unknown_layer_warning(tmp_path):
    resolver = L.RoleResolver.from_rules()
    assert resolver.match("Cut") == "cut"
    assert resolver.match("Crease") == "crease"
    assert resolver.match("Glue Code") == "structural"
    assert resolver.match("Glue") == "glue"
    assert resolver.match("UPC A") == "barcode_area"
    assert resolver.match("Dimensions and text") == "structural"
    assert resolver.match("FOLDING CARTON_DYNAMIC.ARD") == "structural"
    assert resolver.match("DESIGN") == "artwork"
    assert resolver.match("Zebra Stuff 42") is None

    model, _, _ = build_pack_model(F.unknown_layer_pdf(tmp_path / "unknown.pdf"))
    assert "UNKNOWN_LAYER_ROLE" in model.warning_codes()
    assert model.ocgs[0].role == "artwork" and model.ocgs[0].role_source == "default"
    assert any("unknown layer" in b.text for b in model.blocks if b.layer_role == "artwork")


def test_child_of_structural_group_is_never_artwork():
    roles = {1: ("structural", "rule"), 2: ("artwork", "default")}
    assert L.item_role([1, 2], roles) == "structural"
    assert L.item_role([2], roles) == "artwork"
    assert L.item_role([], roles) == "artwork"
