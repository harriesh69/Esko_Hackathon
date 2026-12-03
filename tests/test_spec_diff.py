"""Spec vs artwork diff on a synthetic pack where EVERY compared field differs from the content sheet.

The text-pattern rules must classify the artwork text without the sheet, so each field is paired and reported
as DIFF (with both values and both locations), never as NOT_ON_ARTWORK.
"""

import pdf_factory as F

from esko_brief.pipeline.classify import classify

ARTWORK = [
    ("INGREDIENTS: Water, Sugar (5%), Salt.", 6),
    ("ALLERGEN INFORMATION: Contains Milk.", 6),
    ("DIETARY INFORMATION: Suitable for vegetarians.", 6),
    ("Store in a cool, dry place.", 6),
    ("Produced by Test Foods Co., 1 Main St, Town", 6),
    ("Net wt 250g", 6),
    ("Big splashy headline right here!", 18),
    ("Gluten free", 6),
]
SPEC = {
    "Ingredient List": "INGREDIENTS: Water, Sugar (7%), Sea Salt, Pepper.",
    "Allergen Information": "ALLERGEN INFORMATION: Contains Milk, Egg.",
    "Dietary Information": "Suitable for vegans.",
    "Storage Instructions": "Keep refrigerated.",
    "Manufacturer": "Produced by Other Co., Elsewhere",
    "Package Size / Net Weight": "300g",
    "Marketing Copy": "A completely different line!",
    "Claims": "Gluten Free; Organic",
}


def _run(tmp_path):
    pdf = F.text_layout_pdf(tmp_path / "pack.pdf", ARTWORK)
    spec = F.spec_fields_xlsx(tmp_path / "spec.xlsx", SPEC)
    return classify(pdf, spec, use_cache=False)


def test_every_differing_field_is_paired_as_diff(tmp_path):
    r = _run(tmp_path)
    by_field = {}
    for d in r.diff.diffs:
        by_field.setdefault(d.field, []).append(d)
    for field in (
        "allergen_statement",
        "dietary",
        "storage",
        "manufacturer",
        "net_quantity",
        "marketing_copy",
    ):
        rows = by_field[field]
        assert [x.kind for x in rows] == ["DIFF"], field
        assert rows[0].artwork_element_id and rows[0].spec_location.startswith("Sheet A!B"), field
        assert rows[0].spec_value and rows[0].artwork_value, field
    # the only NOT_ON_ARTWORK rows are the deliberately missing ingredient item and claim
    missing = [(x.field, x.item) for x in r.diff.diffs if x.kind == "NOT_ON_ARTWORK"]
    assert missing == [("ingredients", "Pepper"), ("claims", "Organic")]


def test_ingredient_items(tmp_path):
    r = _run(tmp_path)
    ing = {(d.kind, d.item): d for d in r.diff.diffs if d.field == "ingredients"}
    assert ("DIFF", "Sugar") in ing and "percentage (7% vs 5%)" in ing[("DIFF", "Sugar")].detail
    assert ("DIFF", "Sea Salt") in ing  # paired with "Salt" as a name variant
    assert ("NOT_ON_ARTWORK", "Pepper") in ing


def test_claims_and_matches(tmp_path):
    r = _run(tmp_path)
    assert "claims:Gluten Free" in r.diff.matches
    organic = [d for d in r.diff.diffs if d.field == "claims"]
    assert [(d.kind, d.item) for d in organic] == [("NOT_ON_ARTWORK", "Organic")]


def test_cosmetic_differences_are_matches(tmp_path):
    pdf = F.text_layout_pdf(tmp_path / "pack.pdf", [("Store in a cool, dry place", 6), ("Net wt 250g", 6)])
    spec = F.spec_fields_xlsx(
        tmp_path / "spec.xlsx", {"Storage Instructions": "STORE IN A COOL, DRY PLACE.", "Net Weight": "250 g"}
    )
    r = classify(pdf, spec, use_cache=False)
    assert {"storage", "net_quantity"} <= set(r.diff.matches)
    assert not [d for d in r.diff.diffs if d.field in ("storage", "net_quantity")]


def test_leading_qualifier_carried_over_a_list_is_ambiguous(tmp_path):
    pdf = F.text_layout_pdf(
        tmp_path / "pack.pdf", [("INGREDIENTS: Dried Apricots, Figs, Dates, Roasted Almonds, Salt.", 6)]
    )
    spec = F.spec_fields_xlsx(
        tmp_path / "spec.xlsx",
        {
            "Ingredient List": "INGREDIENTS: Dried Apricots, Dried Figs, Dried Dates, Roasted Hazelnuts, Sea Salt."
        },
    )
    r = classify(pdf, spec, use_cache=False)
    rows = {d.item: d for d in r.diff.diffs if d.field == "ingredients"}
    # "Dried" plausibly applies to Figs and Dates (they follow "Dried Apricots")
    for item in ("Dried Figs", "Dried Dates"):
        assert rows[item].kind == "AMBIGUOUS" and "may carry over from 'Dried Apricots'" in rows[item].detail
    # a qualifier with no earlier source is still a real difference
    assert rows["Sea Salt"].kind == "DIFF"
    assert rows["Roasted Hazelnuts"].kind != "AMBIGUOUS"
