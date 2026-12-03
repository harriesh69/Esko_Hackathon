"""Phase 4 on a synthetic pack, with a fake provider. No network, no sample values."""

import json
import re
from types import SimpleNamespace

import pytest

from esko_brief.config import Settings
from esko_brief.llm.client import LLMClient, ProviderResult
from esko_brief.model.elements import ClassifiedPack, LogicalElement, NutritionTable
from esko_brief.model.pack_model import BarcodeInfo, PackModel, Panel, SourceInfo
from esko_brief.model.parsers.allergens import parse_allergens
from esko_brief.model.parsers.ingredients import parse_ingredients
from esko_brief.model.parsers.net_qty import parse_quantities
from esko_brief.pipeline.brief_builder import build_brief
from esko_brief.pipeline.email_parser import ParsedEmail, validate
from esko_brief.pipeline.impact_engine import match_items
from esko_brief.pipeline.proposer import propose
from esko_brief.spec.spec_reader import SpecField, SpecModel

BOX = (0, 0, 10, 10)
EMAIL = (
    "Please move from 200 g to 300 g. We are replacing the butter with olive oil. "
    'Change "Crunch all day!" to "Snap all day!" please. The new barcode is coming later.'
)
CHANGES = [
    {"kind": "net_quantity", "old_value": "200 g", "new_value": "300 g", "email_quote": "move from 200 g to 300 g"},
    {"kind": "ingredient_replace", "old_value": "butter", "new_value": "olive oil",
     "email_quote": "We are replacing the butter with olive oil."},
    {"kind": "copy_replace", "old_value": "Crunch all day!", "new_value": "Snap all day!",
     "email_quote": 'Change "Crunch all day!" to "Snap all day!" please.'},
    {"kind": "barcode", "email_quote": "The new barcode is coming later."},
]  # fmt: skip


def el(kind, text, id, panel="back", **kw):
    if kind == "ingredients":
        kw["ingredients"] = parse_ingredients(text)
    if kind == "allergen":
        kw["allergens"] = parse_allergens(text)
    if kind == "net_qty":
        kw["quantities"] = parse_quantities(text)
    return LogicalElement(
        id=id, kind=kind, confidence=kw.pop("confidence", "RULE"), text=text, bbox=BOX, union_bbox=BOX,
        panel_id=panel, panel_name=panel, **kw
    )  # fmt: skip


def pack():
    panels = [
        Panel(id=p, name=p, role="main", is_pdp=p == "front", polygon=[], bbox=BOX, area=1)
        for p in ("front", "back")
    ]
    source = SourceInfo(path="x", sha256="x", page_count=1, page_width=1, page_height=1)
    model = PackModel(source=source, panels=panels, barcode=BarcodeInfo(found=True, upc_a="111111111117"))
    table = NutritionTable(
        format="us_fda", servings_per_container=4, serving_size_amount=50, serving_size_text="50"
    )
    elements = [
        el("net_qty", "200g", "e1"),
        el("ingredients", "INGREDIENTS: Oats, Butter (5%), Salt.", "e2"),
        el("marketing_copy", "Crunch all\nday!", "e3"),
        el("marketing_copy", "Made with care.", "e4"),
        el("dietary", "Suitable for vegans.", "e5"),
        el("nutrition_panel_us", "Nutrition Facts", "e6", nutrition=table),
        el("storage", "Keep refrigerated.", "e7"),
        el("barcode", "UPC-A", "e8"),
    ]
    fields = [
        SpecField(key="net_quantity", label="Net weight", value="200g", cell="S!B1"),
        SpecField(key="bpn", label="BPN", value="AB-200G-X", cell="S!B2"),
        SpecField(key="nutritive_sweetener", label="Sweetener", value="Sugar", cell="S!B3"),
    ]
    return SimpleNamespace(
        model=model,
        elements=ClassifiedPack(pack_sha256="x", elements=elements),
        spec=SpecModel(path="x", sheet="S", fields=fields),
        diff=None,
    )


def email(changes=CHANGES, text=EMAIL):
    return validate(ParsedEmail(changes=changes), text)


def brief(answers=None, changes=CHANGES):
    return build_brief(pack(), email(changes), None, answers)


def rows(b, element):
    return [r for r in b.rows if r.element.startswith(element)]


# ------------------------------------------------------------------------------------------- parser guards


def test_valid_requests_pass():
    assert [c.id for c in email().changes] == ["c1", "c2", "c3", "c4"]
    assert not email().rejected and not email().not_understood


def test_invented_quote_value_or_number_is_rejected():
    bad = [
        {"kind": "barcode", "email_quote": "Change the barcode to something."},
        {"kind": "net_quantity", "new_value": "350 g", "email_quote": "move from 200 g to 300 g"},
        {"kind": "ingredient_add", "new_value": "honey", "email_quote": "We are replacing the butter with olive oil."},
        {"kind": "ingredient_replace", "old_value": "butter", "email_quote": "We are replacing the butter with olive oil."},
    ]  # fmt: skip
    result = email(bad)
    assert not result.changes and len(result.rejected) == 4


def test_sentences_without_a_change_are_reported():
    assert any("barcode" in s for s in email(CHANGES[:3]).not_understood)


# ------------------------------------------------------------------------------------------------- effects


def test_net_weight_effects():
    b = brief()
    net = rows(b, "Net quantity statement")[0]
    assert (net.current, net.confidence) == ("200g", "NEEDS_ANSWER")
    question = next(q for q in b.questions if q.id == "c1.net_format")
    assert question.default == "NET WT 10.58 OZ (300 g)"  # computed
    assert rows(b, "Net quantity on principal")
    assert rows(b, "Content sheet: net quantity")[0].new == "300 g"
    assert next(q for q in b.questions if q.id == "c1.id_B2").default == "AB-300G-X"
    assert rows(b, "Carton dieline") and "+50%" in rows(b, "Carton dieline")[0].reason


def test_ingredient_effects_and_conflicts():
    b = brief()
    item = rows(b, "Ingredients: Butter")[0]
    assert item.new == "Olive Oil (TBD%)" and item.confidence == "NEEDS_ANSWER"
    assert "Resolves: vegan claim contradicts the contents." in item.reason
    assert not rows(b, "Claim")
    assert rows(b, "Nutrition Facts values")[0].confidence == "NEEDS_ANSWER"


def test_artwork_and_sheet_disagreement_is_asked():
    p = pack()
    p.spec.fields.append(
        SpecField(key="ingredients", label="Ingredients", value="Oats, Butter (9%), Salt", cell="S!B4")
    )
    b = build_brief(p, email(), None)
    q = next(q for q in b.questions if q.id == "c2.source_conflict")
    assert "5%" in q.text and "9%" in q.text
    assert "disagree" in rows(b, "Content sheet: ingredient list")[0].reason


def test_claim_that_still_conflicts_gets_a_row():
    changes = [{"kind": "ingredient_replace", "old_value": "butter", "new_value": "honey",
                "email_quote": "swap the butter for honey"}]  # fmt: skip
    b = build_brief(pack(), validate(ParsedEmail(changes=changes), "Please swap the butter for honey."), None)
    claim = rows(b, "Claim")[0]
    assert claim.element_ids == ["e5"] and "Honey" in claim.reason
    assert "Still conflicts" in rows(b, "Ingredients: Butter")[0].reason


def test_copy_is_matched_by_quoted_text_only():
    copy = rows(brief(), "Marketing copy")
    assert [(r.element_ids, r.new, r.confidence) for r in copy] == [(["e3"], "Snap all day!", "CERTAIN")]


def test_four_pounds_and_over_gets_no_statement():
    text = "Please move from 200 g to 2000 g."
    change = {"kind": "net_quantity", "old_value": "200 g", "new_value": "2000 g", "email_quote": text}
    b = one_change(change, text)
    q = question(b, "c1.net_format")
    assert (q.group, q.default) == ("must_answer", None)
    for row in (rows(b, "Net quantity statement")[0], rows(b, "Net quantity on principal")[0]):
        assert (row.new, row.confidence) == ("TBD", "NEEDS_ANSWER")
        assert "4 lb and over is not implemented (21 CFR 101.7, unverified)" in row.reason


def test_barcode_rows_share_one_confidence():
    p = pack()
    p.spec.fields.append(SpecField(key="upc", label="UPC", value="1 11111 11111 7", cell="S!B9"))
    b = build_brief(p, email(), None)
    printed, sheet = rows(b, "Barcode")[0], rows(b, "Content sheet: UPC")[0]
    assert (printed.confidence, printed.new) == (sheet.confidence, sheet.new)


def test_barcode_placeholder():
    row = rows(brief(), "Barcode")[0]
    assert "awaiting GS1" in row.new and row.current == "111111111117"


def test_unmatched_ingredient_asks():
    changes = [{"kind": "ingredient_remove", "old_value": "olive oil",
                "email_quote": "We are replacing the butter with olive oil."}]  # fmt: skip
    b = brief(changes=changes)
    assert next(q for q in b.questions if q.id == "c1.which_ingredient").options
    assert rows(b, "Ingredients")[0].confidence == "NEEDS_ANSWER"


def test_vague_request_gives_a_question_and_no_row():
    changes = [{"kind": "vague", "email_quote": "The new barcode is coming later."}]
    b = brief(changes=changes)
    assert not b.rows and b.questions[0].id == "c1.clarify"


# --------------------------------------------------------------------------------- answers, lists, numbers


def test_answers_update_rows():
    b = brief({"c2.percent": "4", "c1.serving_size_g": "60", "c1.net_format": "designer"})
    item = rows(b, "Ingredients: Butter")[0]
    assert (item.new, item.confidence) == ("Olive Oil (4%)", "CERTAIN")
    assert "user answer c2.percent = 4" in item.source
    assert rows(b, "Servings")[0].new.startswith("5 (computed")
    net = rows(b, "Net quantity statement")[0]
    assert net.deferred and net.confidence == "NEEDS_ANSWER"


def test_bad_numeric_answer_is_not_accepted():
    b = brief({"c1.serving_size_g": "a few"})
    q = next(q for q in b.questions if q.id == "c1.serving_size_g")
    assert q.answer is None and q.problem


def test_every_row_has_a_source_and_every_question_a_reason():
    b = brief()
    assert all(r.source.startswith('Email: "') for r in b.rows)
    assert all(q.why for q in b.questions)
    assert [r.n for r in b.rows] == list(range(1, len(b.rows) + 1))


def test_no_untraceable_numbers():
    b, p = brief(), pack()
    inputs = EMAIL + " ".join(e.text for e in p.elements.elements) + " ".join(f.value for f in p.spec.fields)
    inputs += " 111111111117 4 50"  # barcode, servings, serving size on the pack
    computed = {"10.58", "6", "50"}  # ounces, servings, % change
    known = set(re.findall(r"\d+(?:\.\d+)?", inputs)) | computed
    for r in b.rows:
        assert set(re.findall(r"(?<![A-Za-z\d.])\d+(?:\.\d+)?", r.new)) <= known, r


def test_do_not_change_excludes_changed_elements():
    keep = {k.element_id for k in brief().do_not_change}
    assert {"e4", "e7"} <= keep and not keep & {"e1", "e2", "e3", "e8"}


# ------------------------------------------------------------------------------------------ what-else pass


class Fake:
    def __init__(self, payload):
        self.payload = payload

    def complete(self, model, system, parts, schema, effort):
        return ProviderResult(json.dumps(self.payload), "end_turn", 10, 10)


def test_proposals_are_checked(tmp_path):
    def item(element_id, suggestion="Check this.", change_id="c2"):
        return {"element_id": element_id, "change_id": change_id, "suggestion": suggestion, "reason": "r"}

    payload = {"items": [item("e7"), item("e99"), item("e2"), item("e4", "Say 12 g of fat.")]}
    client = LLMClient(Settings(cache_dir=tmp_path), Fake(payload))
    extra, notes = propose(pack().elements, email().changes, brief().rows, client)
    assert [(r.element_ids, r.confidence) for r in extra] == [(["e7"], "AI_SUGGESTED")]
    assert len(notes) == 3


# -------------------------------------------------------------------------------- every answer has an effect


def organic_pack():
    p = pack()
    p.elements.elements.append(el("claim_text", "All organic.", "e9"))
    p.elements.elements.append(el("allergen", "Contains: nothing.", "e10"))
    p.spec.fields.append(
        SpecField(key="ingredients", label="Ingredients", value="Oats, Butter (9%), Salt", cell="S!B4")
    )
    return p


def organic_brief(answers=None):
    return build_brief(organic_pack(), email(), None, answers)


def question(b, qid):
    return next(q for q in b.questions if q.id == qid)


def test_question_groups_and_defaults():
    b = organic_brief()
    groups = {q.id: (q.group, q.default) for q in b.questions}
    for qid in ("c2.percent", "c1.serving_size_g", "recipe.nutrition", "c1.carton"):
        assert groups[qid] == ("must_answer", None), qid
    for qid, default in [
        ("c2.organic", "yes"),
        ("c2.source_conflict", "artwork"),
        ("c2.allergen", "no change"),
        ("c1.id_B2", "AB-300G-X"),
        ("c1.net_format", "NET WT 10.58 OZ (300 g)"),
    ]:
        assert groups[qid] == ("confirm_default", default), qid


def test_organic_answer_renames_the_ingredient():
    open_item = rows(organic_brief(), "Ingredients: Butter")[0]
    assert open_item.new == "Olive Oil (TBD%)"
    b = organic_brief({"c2.organic": True, "c2.percent": "4", "c2.source_conflict": "artwork"})
    item = rows(b, "Ingredients: Butter")[0]
    assert (item.new, item.confidence) == ("Organic Olive Oil (4%)", "CERTAIN")
    assert rows(b, "Content sheet: ingredient list")[0].new == "Organic Olive Oil (4%)"
    no = rows(organic_brief({"c2.organic": "no"}), "Ingredients: Butter")[0]
    assert no.new.startswith("Olive Oil") and "review the pack's organic claim" in no.reason


@pytest.mark.parametrize(("choice", "value"), [("artwork", "Butter (5%)"), ("content sheet", "Butter (9%)")])
def test_source_choice_sets_the_current_value(choice, value):
    b = organic_brief({"c2.source_conflict": choice})
    assert f"confirmed current value: {value}" in rows(b, "Content sheet: ingredient list")[0].current
    assert value.split("(")[1].rstrip(")") + " today" in question(b, "c2.percent").text


def test_allergen_answers():
    assert not rows(organic_brief(), "Allergen")
    same = organic_brief({"c2.allergen": "no change"})
    assert not rows(same, "Allergen")
    assert "Allergens confirmed unchanged" in rows(same, "Ingredients: Butter")[0].reason
    changed = rows(organic_brief({"c2.allergen": "May contain sesame."}), "Allergen")[0]
    assert (changed.new, changed.element_ids) == ("May contain sesame.", ["e10"])


@pytest.mark.parametrize(
    ("qid", "answer", "element"),
    [
        ("c1.net_format", "NET WT 11 OZ (300 g)", "Net quantity statement"),
        ("c1.id_B2", "AB-300-Y", "Content sheet: BPN"),
        ("c1.carton", "new dieline needed", "Carton dieline"),
        ("recipe.nutrition", "see lab sheet", "Nutrition Facts values"),
    ],
)
def test_other_answers_update_their_row(qid, answer, element):
    assert rows(organic_brief({qid: answer}), element)[0].new == answer


def test_front_panel_answer_can_remove_the_row():
    assert not rows(organic_brief({"c1.pdp": "no"}), "Net quantity on principal")


def test_claim_answer_and_copy_location_update_rows():
    changes = [
        {"kind": "ingredient_replace", "old_value": "butter", "new_value": "honey", "email_quote": "swap butter for honey"},
        {"kind": "copy_remove", "old_value": "Old line", "email_quote": 'drop "Old line"'},
    ]  # fmt: skip
    mail = validate(ParsedEmail(changes=changes), 'Please swap butter for honey and drop "Old line".')
    first = build_brief(pack(), mail, None)
    qid = next(q.id for q in first.questions if q.id.startswith("claim."))
    b = build_brief(pack(), mail, None, {qid: "remove", "c2.which_element": "Side panel"})
    assert rows(b, "Claim")[0].new == "remove"
    assert rows(b, "Copy")[0].location == "Side panel"


def test_answer_outside_the_options_is_rejected():
    q = question(organic_brief({"c2.organic": "maybe"}), "c2.organic")
    assert q.answer is None and q.problem


# ------------------------------------------------------------------------------------------ evaluation fixes


def test_us_unit_without_old_value():
    changes = [{"kind": "net_quantity", "new_value": "10 oz", "email_quote": "going to 10 oz"}]
    b = build_brief(pack(), validate(ParsedEmail(changes=changes), "We are going to 10 oz."), None)
    assert question(b, "c1.net_format").default == "NET WT 10 OZ (283 g)"
    assert question(b, "c1.id_B2").default == "AB-283G-X"  # old value taken from the artwork
    assert "283 g (10 oz)" in rows(b, "Content sheet: net quantity")[0].new
    assert "+42%" in rows(b, "Carton dieline")[0].reason


def test_singular_matches_plural():
    items = parse_ingredients("INGREDIENTS: Seed Oils, Glass Noodles.").items
    assert [i.name for i in match_items(items, "oil")] == ["Seed Oils"]
    assert [i.name for i in match_items(items, "glass noodle")] == ["Glass Noodles"]


def test_allergen_ingredient_gets_a_contains_default():
    changes = [{"kind": "ingredient_replace", "old_value": "butter", "new_value": "cashews",
                "email_quote": "swap butter for cashews"}]  # fmt: skip
    p = organic_pack()
    p.elements.elements[1] = el("ingredients", "INGREDIENTS: Walnuts, Butter (5%).", "e2")
    b = build_brief(p, validate(ParsedEmail(changes=changes), "Please swap butter for cashews."), None)
    q = question(b, "c1.allergen")
    assert (q.group, q.default) == ("confirm_default", "Contains: Cashew, Walnut.")
    assert rows(b, "Allergen")[0].confidence == "NEEDS_ANSWER"


def test_ingredient_missing_from_the_sheet_is_asked():
    p = pack()
    p.spec.fields.append(SpecField(key="ingredients", label="Ingredients", value="Oats, Salt", cell="S!B4"))
    b = build_brief(p, email(), None)
    assert "content sheet" in question(b, "c2.sheet_missing").text
    assert not rows(b, "Content sheet: ingredient list")
    b = build_brief(p, email(), None, {"c2.sheet_missing": "update the content sheet"})
    assert rows(b, "Content sheet: ingredient list")[0].new == "add Olive Oil"


# ------------------------------------------------------------------------- unquoted copy, percentages, retraction


def one_change(change, text, p=None, answers=None):
    mail = validate(ParsedEmail(changes=[{**change, "email_quote": text}]), text)
    return build_brief(p or pack(), mail, None, answers)


TAGLINE = {"kind": "copy_replace", "target": "tagline", "new_value": "Snap all day"}
TAGTEXT = "Change the tagline to 'Snap all day'."


def test_unquoted_line_with_several_candidates_is_asked():
    b = one_change(TAGLINE, TAGTEXT)
    q = question(b, "c1.which_line")
    assert q.group == "must_answer" and q.options == ["Crunch all day!", "Made with care."]
    assert [(r.element_ids, r.confidence) for r in b.rows] == [([], "NEEDS_ANSWER")]
    b = one_change(TAGLINE, TAGTEXT, answers={"c1.which_line": "Made with care."})
    assert [(r.element_ids, r.confidence) for r in rows(b, "Marketing copy")] == [(["e4"], "CERTAIN")]


def test_unquoted_line_with_one_candidate_needs_confirmation():
    p = pack()
    p.elements.elements = [e for e in p.elements.elements if e.id != "e4"]
    b = one_change(TAGLINE, TAGTEXT, p)
    q = question(b, "c1.confirm_line")
    assert q.default == "yes" and q.text == "Replace 'Crunch all day!' with 'Snap all day'?"
    assert rows(b, "Marketing copy")[0].confidence == "NEEDS_ANSWER"
    assert not one_change(TAGLINE, TAGTEXT, p, {"c1.confirm_line": "no"}).rows


def test_content_sheet_preselects_the_tagline():
    p = pack()
    p.spec.fields.append(
        SpecField(key="marketing_copy", label="Marketing", value="Made with care.", cell="S!B7")
    )
    b = one_change(TAGLINE, TAGTEXT, p)
    q = question(b, "c1.which_line")
    assert (q.group, q.default, q.answer) == ("confirm_default", "Made with care.", None)
    assert [(r.element_ids, r.confidence) for r in rows(b, "Marketing copy")] == [(["e4"], "NEEDS_ANSWER")]
    b = one_change(TAGLINE, TAGTEXT, p, {"c1.which_line": "Crunch all day!"})
    assert rows(b, "Marketing copy")[0].current == "Crunch all day!"


def test_percentage_change():
    p = pack()
    p.spec.fields += [
        SpecField(key="ingredients", label="Ingredients", value="Oats, Butter (5%), Salt", cell="S!B4"),
        SpecField(key="product_notes", label="Notes", value="Real butter", cell="S!B5"),
    ]
    change = {"kind": "percentage_change", "target": "butter", "new_value": "8%"}
    b = one_change(change, "The butter is now 8%.", p)
    assert rows(b, "Ingredients: Butter")[0].new == "Butter (8%)"
    assert rows(b, "Content sheet: ingredient list")[0].new == "Butter (8%)"
    assert question(b, "recipe.nutrition").group == "must_answer"
    assert question(b, "c1.mention_B5").default == "no change"


def test_removed_claim_is_flagged_in_the_sheet():
    p = pack()
    p.spec.fields.append(SpecField(key="claims", label="Claims", value="Vegan; Tasty", cell="S!B6"))
    b = one_change({"kind": "claim_remove", "old_value": "vegan"}, "Please drop vegan.", p)
    assert question(b, "c1.sheet_claim_B6").default == "Tasty"
    assert rows(b, "Content sheet: Claims")[0].confidence == "NEEDS_ANSWER"


def test_retraction_is_noted_and_ignored():
    text = "Move to 500 g. Actually scratch that."
    b = one_change({"kind": "retracted"}, text)
    assert not b.rows and any("retracted in the email and ignored" in n for n in b.notes)


# ------------------------------------------------------------------------------------- answer guards (review)


def test_nutrition_answer_needs_lab_values():
    bad = brief({"recipe.nutrition": "1"})
    q = next(q for q in bad.questions if q.id == "recipe.nutrition")
    assert q.answer is None and "lab values" in q.problem
    assert rows(bad, "Nutrition Facts values")[0].new == "TBD"
    good = brief({"recipe.nutrition": "Calories 160, Total Fat 7g, Sodium 20mg"})
    assert rows(good, "Nutrition Facts values")[0].new == "Calories 160, Total Fat 7g, Sodium 20mg"
    assert question(brief({"recipe.nutrition": "160, 7, 20"}), "recipe.nutrition").problem
    deferred = brief({"recipe.nutrition": "designer"})
    assert rows(deferred, "Nutrition Facts values")[0].new.endswith("designer to confirm")


def test_keeping_a_conflicting_claim_is_marked_unresolved():
    changes = [{"kind": "ingredient_replace", "old_value": "butter", "new_value": "honey",
                "email_quote": "swap butter for honey"}]  # fmt: skip
    mail = validate(ParsedEmail(changes=changes), "Please swap butter for honey.")
    qid = next(q.id for q in build_brief(pack(), mail, None).questions if q.id.startswith("claim."))
    claim = rows(build_brief(pack(), mail, None, {qid: "keep"}), "Claim")[0]
    assert claim.new == "keep (conflict unresolved)"
    assert claim.reason.startswith("Kept at the user's request, but the conflict remains.")


def test_a_serving_size_answer_becomes_a_row():
    assert rows(brief({}), "Serving size") == []
    row = rows(brief({"c1.serving_size_g": "60"}), "Serving size")[0]
    assert row.new == "60g" and "c1.serving_size_g" in row.question_ids
