"""PDF markup input: comments -> change requests. Synthetic PDFs, no model."""

import pymupdf
import pytest

from esko_brief.model.elements import LogicalElement
from esko_brief.model.parsers.ingredients import parse_ingredients
from esko_brief.pipeline.markup import (
    Comment,
    add_comments,
    attach,
    by_rules,
    clean_artwork,
    read_comments,
    read_markup,
)

LIST = "INGREDIENTS: Oats (60%), Butter (5%), Sugar, Salt."
LINES = {"copy": (20, 40, "Crunch all day"), "net": (20, 80, "200 g"), "list": (20, 120, LIST),
         "claim": (20, 160, "LOW FAT"), "code": (250, 160, "UPC 0123")}  # fmt: skip
KINDS = {
    "copy": "marketing_copy",
    "net": "net_qty",
    "list": "ingredients",
    "claim": "claim_badge",
    "code": "barcode",
}


def artwork() -> bytes:
    doc = pymupdf.open()
    page = doc.new_page(width=400, height=200)
    for x, y, text in LINES.values():
        page.insert_text((x, y), text, fontsize=9)
    return doc.tobytes()


def elements() -> list[LogicalElement]:
    page = pymupdf.open(stream=artwork(), filetype="pdf")[0]
    out = []
    for key, (_, _, text) in LINES.items():
        box = page.search_for(text)[0]
        kw = {"ingredients": parse_ingredients(text)} if KINDS[key] == "ingredients" else {}
        out.append(LogicalElement(id=key, kind=KINDS[key], confidence="RULE", text=text, bbox=tuple(box),
                                  union_bbox=tuple(box), panel_id="p", panel_name="back", **kw))  # fmt: skip
    return out


def changes(specs):
    pdf = add_comments(artwork(), specs)
    return read_markup(pdf, elements(), client=None)


def kinds(result):
    return [(c.kind, c.old_value or c.target, c.new_value) for c in result.email.changes]


def test_comments_are_read_with_the_text_they_mark():
    pdf = add_comments(artwork(), [{"type": "strike-out", "text": "200 g", "comment": "300 g"},
                                   {"type": "note", "text": "LOW FAT", "comment": "Is this right?"}])  # fmt: skip
    found = {c.type: c for c in read_comments(pdf)}
    assert found["strike-out"].marked == "200 g" and found["strike-out"].comment == "300 g"
    assert found["note"].marked == "" and found["note"].comment == "Is this right?"


@pytest.mark.parametrize(
    ("spec", "expected"),
    [
        ({"type": "strike-out", "text": "200 g", "comment": "300 g"}, ("net_quantity", "200 g", "300 g")),
        (
            {"type": "strike-out", "text": "Crunch all day", "comment": "Snap all night"},
            ("copy_replace", "Crunch all day", "Snap all night"),
        ),  # fmt: skip
        (
            {"type": "highlight", "text": "Crunch all day", "comment": "replace with Snap"},
            ("copy_replace", "Crunch all day", "Snap"),
        ),  # fmt: skip
        (
            {"type": "highlight", "text": "Crunch all day", "comment": "-> Snap"},
            ("copy_replace", "Crunch all day", "Snap"),
        ),
        (
            {"type": "strike-out", "text": "Crunch all day", "comment": ""},
            ("copy_remove", "Crunch all day", None),
        ),
        (
            {"type": "strike-out", "text": "Butter (5%)", "comment": "Olive Oil"},
            ("ingredient_replace", "Butter", "Olive Oil"),
        ),  # fmt: skip
        (
            {"type": "strike-out", "text": "Butter (5%)", "comment": "4%"},
            ("percentage_change", "Butter", "4%"),
        ),
        ({"type": "strike-out", "text": "Sugar", "comment": "delete"}, ("ingredient_remove", "Sugar", None)),
        (
            {"type": "note", "text": "Oats", "comment": "add Chia Seeds"},
            ("ingredient_add", None, "Chia Seeds"),
        ),
        ({"type": "highlight", "text": "LOW FAT", "comment": "remove"}, ("claim_remove", "LOW FAT", None)),
        (
            {"type": "note", "text": "UPC 0123", "comment": "New barcode coming, leave it empty"},
            ("barcode", None, None),
        ),
    ],
)
def test_clear_comments_are_read_by_rules(spec, expected):
    result = changes([spec])
    assert result.by_rule == 1 and kinds(result) == [expected] and result.email.rejected == []


def test_questions_are_not_guessed_offline():
    result = changes(
        [{"type": "note", "text": "LOW FAT", "comment": "Is this claim still OK? Check with legal."}]
    )
    assert result.email.changes == [] and len(result.email.not_understood) == 1


def test_every_quote_is_in_the_request_text():
    result = changes([{"type": "strike-out", "text": "200 g", "comment": "300 g"},
                      {"type": "strike-out", "text": "Butter (5%)", "comment": "Olive Oil"}])  # fmt: skip
    assert all(c.email_quote in result.text for c in result.email.changes)


def test_a_note_attaches_to_the_nearest_element():
    c = Comment(n=1, type="note", marked="", comment="x", rect=(60, 70, 70, 80))  # just right of "200 g"
    attach([c], elements())
    assert c.element_id == "net" and c.marked == "200 g"


def test_replies_are_merged_into_their_comment():
    doc = pymupdf.open(stream=artwork(), filetype="pdf")
    page = doc[0]
    strike = page.add_strikeout_annot(page.search_for("Crunch all day", quads=True))
    reply = page.add_text_annot((100, 30), "Snap all night")
    reply.set_irt_xref(strike.xref)
    found = read_comments(doc.tobytes())
    assert len(found) == 1 and found[0].comment == "Snap all night"


def test_clean_artwork_has_no_comments_and_the_same_text():
    pdf = add_comments(artwork(), [{"type": "strike-out", "text": "200 g", "comment": "300 g"}])
    clean = pymupdf.open(stream=clean_artwork(pdf), filetype="pdf")
    assert list(clean[0].annots()) == [] and "200 g" in clean[0].get_text()


def test_a_question_comment_is_not_a_new_value():
    assert by_rules(Comment(n=1, type="strike-out", marked="Crunch all day", comment="Should this change?",
                            rect=(0, 0, 1, 1)), elements()[0]) is None  # fmt: skip
