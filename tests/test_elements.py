"""Logical elements: copies merge into one element; rule classification; spec confirms but is not required."""

import pdf_factory as F
import pymupdf

from esko_brief.model.element_classifier import TextFeatures, classify_text, match_rules
from esko_brief.pipeline.classify import classify
from esko_brief.text_norm import normalize


def _f(text, ratio=1.0, badge=False):
    return TextFeatures(text=text, font_ratio=ratio, inside_badge=badge)


def test_pattern_rules_without_spec():
    cases = {
        "INGREDIENTS: Water, Salt.": "ingredients",
        "ALLERGEN INFORMATION: Contains Milk.": "allergen",
        "Contains: Soy": "allergen",
        "DIETARY INFORMATION: Suitable for vegans.": "dietary",
        "Produced by Example Foods Ltd, 1 Road, Town": "manufacturer",
        "Store in a cool, dry place.": "storage",
        "Net Wt 16 oz (454 g)": "net_qty",
        "250g": "net_qty",
        "Gluten free": "claim_text",
        "Certified organic, non-GMO and vegan, with no artificial colours.": "claim_text",
    }
    for text, kind in cases.items():
        assert match_rules(_f(text)) is not None and match_rules(_f(text))[0] == kind, text
    assert match_rules(_f("NO ADDED SUGAR", badge=True))[0] == "claim_badge"
    assert match_rules(_f("Crunchy mornings start right here!", ratio=2.0))[0] == "marketing_copy"
    assert (
        match_rules(_f("Crunchy mornings start right here!", ratio=1.0)) is None
    )  # body-size text: undecided
    assert match_rules(_f("HELLO")) is None


def test_normalize():
    assert normalize("  “Hello”\nWorld!  ") == normalize('"hello" world')
    assert normalize("INGREDIENTS: Salt.", r"^ingredients?\s*:\s*") == "salt"
    assert normalize("Crys-\ntallized") == "crystallized"


def test_spec_match_confirms_or_decides(tmp_path):
    spec_path = F.spec_fields_xlsx(
        tmp_path / "s.xlsx",
        {"Marketing Copy": "Shine bright every day", "Storage Instructions": "Store in a cool, dry place."},
    )
    from esko_brief.spec.spec_reader import read_spec

    spec = read_spec(spec_path)
    d = classify_text(_f("Shine bright every day"), spec)  # no pattern matches; spec decides
    assert (d.kind, d.rule_id, d.spec_key) == (
        "marketing_copy",
        "spec_match:marketing_copy",
        "marketing_copy",
    )
    d = classify_text(_f("Store in a cool,  dry place"), spec)  # pattern + spec agree
    assert d.kind == "storage" and d.rule_id == "storage.phrase+spec_match:storage"
    d = classify_text(_f("Something unrelated"), spec)
    assert d.kind is None


def test_identical_copies_are_one_element(tmp_path):
    doc = pymupdf.open()
    page = doc.new_page(width=300, height=200)
    oc = doc.add_ocg("Design")
    page.insert_text((20, 50), "Twice printed", fontsize=12, oc=oc)
    page.insert_text((20, 50), "Twice printed", fontsize=12, render_mode=2, oc=oc)
    page.insert_text((20, 50), "Twice printed", fontsize=12, oc=oc)
    path = tmp_path / "copies.pdf"
    doc.save(path)
    r = classify(path, use_cache=False)
    els = [e for e in r.elements.elements if normalize(e.text) == "twice printed"]
    assert len(els) == 1
    roles = [c.role for c in els[0].copies]
    assert roles.count("primary") == 1 and roles.count("copy") == 2
