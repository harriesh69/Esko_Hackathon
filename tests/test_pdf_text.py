"""Spans -> lines -> blocks on synthetic text layouts."""

import pdf_factory as F
import pymupdf

from esko_brief.extract import pdf_text as T


def _lines(page: pymupdf.Page) -> list[str]:
    tt = page.get_texttrace()
    spans = T.read_spans(tt, [[] for _ in tt], ["artwork"] * len(tt), {}, page.rect)
    return [ln.text for ln in T.build_lines(T.dedupe_spans(spans))]


def _page():
    doc = pymupdf.open()
    return doc, doc.new_page(width=400, height=300)


def test_glyphs_along_an_arc_form_one_line():
    doc, page = _page()
    F.arc_text_page(page, "CURVED TEXT")
    assert _lines(page) == ["CURVED TEXT"]


def test_tracked_letters_without_space_glyphs():
    doc, page = _page()
    x = 20.0
    for ch in "PACK":  # one span per letter, uniform tracking of 0.3 em
        page.insert_text((x, 50), ch, fontsize=10)
        x += pymupdf.get_text_length(ch, fontsize=10) + 3
    x += 9  # a clearly wider gap = word break
    for ch in "ME":
        page.insert_text((x, 50), ch, fontsize=10)
        x += pymupdf.get_text_length(ch, fontsize=10) + 3
    assert _lines(page) == ["PACK ME"]


def test_letter_spaced_text_with_space_glyphs_collapses():
    doc, page = _page()
    page.insert_text((20, 50), "P A C K   M E", fontsize=10)
    assert _lines(page) == ["PACK ME"]


def test_fill_and_stroke_copies_dedupe_to_one_span():
    doc, page = _page()
    page.insert_text((20, 50), "Outlined title", fontsize=14, render_mode=2)
    tt = page.get_texttrace()
    assert {s["type"] for s in tt} == {0, 1}
    spans = T.dedupe_spans(T.read_spans(tt, [[] for _ in tt], ["artwork"] * len(tt), {}, page.rect))
    content = [s for s in spans if s.text.strip() and not s.duplicate_of]
    assert len(content) == 1 and content[0].render == "fill+stroke"


def test_identical_copy_is_flagged_and_not_repeated():
    doc, page = _page()
    page.insert_text((20, 50), "Twice", fontsize=12)
    page.insert_text((20, 50), "Twice", fontsize=12)
    assert _lines(page) == ["Twice"]


def test_multiline_span_splits_into_lines_and_unit_glyphs_join():
    doc, page = _page()
    page.insert_text((20, 50), "first line\nsecond line", fontsize=10)
    page.insert_text((20, 120), "3.8", fontsize=10)
    page.insert_text((20 + pymupdf.get_text_length("3.8", fontsize=10) + 0.5, 120), "g", fontsize=8)
    assert _lines(page) == ["first line", "second line", "3.8g"]


def test_blocks_group_paragraph_and_keep_separate_colours_apart():
    doc, page = _page()
    page.insert_text((20, 50), "INGREDIENTS:", fontsize=6)
    page.insert_text((120, 50), "Water,", fontsize=6)  # justified: far right on the same baseline
    # justified paragraph: the next line runs the full width, under "Water,"
    page.insert_text((20, 57.5), "Salt, Sugar and a few more things in it.", fontsize=6)
    page.insert_text((20, 64), "Red line under it", fontsize=6, color=(1, 0, 0))
    tt = page.get_texttrace()
    spans = T.dedupe_spans(T.read_spans(tt, [[] for _ in tt], ["artwork"] * len(tt), {}, page.rect))
    groups = T.build_blocks(T.build_lines(spans))
    by_id = {s.id: s for s in spans}
    texts = sorted(T.make_block("b", g, by_id).text for g in groups)
    assert texts == ["INGREDIENTS: Water,\nSalt, Sugar and a few more things in it.", "Red line under it"]
