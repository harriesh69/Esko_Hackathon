"""The 'after' mock-up: what gets drawn, copy-fit, and that the old text is really gone. Synthetic PDFs only."""

import pymupdf
import pytest

from esko_brief.export.pdf import annotated_pdf
from esko_brief.model.elements import LogicalElement
from esko_brief.model.parsers.ingredients import parse_ingredients
from esko_brief.pipeline.impact_engine import BriefRow
from esko_brief.preview.copyfit import check, min_legible
from esko_brief.preview.plan import ingredient_paragraph, plan
from esko_brief.preview.render import render_after

LIST = "INGREDIENTS: Oats (60%), Butter (5%), Sugar, Salt."


def artwork() -> tuple[pymupdf.Document, dict[str, LogicalElement]]:
    doc = pymupdf.open()
    page = doc.new_page(width=400, height=300)
    page.insert_textbox((20, 20, 220, 60), "Crunch all day!", fontsize=14)
    page.insert_textbox((20, 80, 160, 130), LIST, fontsize=7)
    page.insert_text((20, 170), "200 g", fontsize=12)
    page.insert_text((250, 170), "Keep this line", fontsize=10)
    page.insert_textbox((20, 200, 120, 260), "Nutrition 100 kcal", fontsize=8)

    def el(id, kind, text, box, **kw):
        if kind == "ingredients":
            kw["ingredients"] = parse_ingredients(text)
        found = page.search_for(text.split()[0])[0]
        box = pymupdf.Rect(box) if box else pymupdf.Rect(found)
        return LogicalElement(id=id, kind=kind, confidence="RULE", text=text, bbox=tuple(box),
                              union_bbox=tuple(box), panel_id="back", panel_name="back", **kw)  # fmt: skip

    words = page.get_text("words")

    def box_of(*texts):
        rects = [pymupdf.Rect(w[:4]) for w in words if w[4] in texts]
        out = rects[0]
        for r in rects[1:]:
            out |= r
        return out

    els = {
        "copy": el("e1", "marketing_copy", "Crunch all day!", box_of("Crunch", "all", "day!")),
        "ingr": el("e2", "ingredients", LIST, box_of(*LIST.split())),
        "net": el("e3", "net_qty", "200 g", box_of("200", "g")),
        "keep": el("e4", "storage", "Keep this line", box_of("Keep", "this", "line")),
        "nutr": el("e5", "nutrition_panel_us", "Nutrition 100 kcal", box_of("Nutrition", "100", "kcal")),
    }
    return doc, els


def row(n, element, current, new, ids, confidence="CERTAIN", **kw):
    return BriefRow(n=n, key=f"k{n}", element=element, current=current, new=new, location="Back panel",
                    reason="r", source="s", confidence=confidence, element_ids=ids, **kw)  # fmt: skip


def modes(edits):
    return {(e.element_id, e.mode) for e in edits}


# -------------------------------------------------------------------------------------------------- plan


def test_modes_follow_the_row():
    doc, els = artwork()
    rows = [
        row(1, "Marketing copy", "Crunch all day!", "Snap all day!", ["e1"]),
        row(2, "Net quantity statement", "200 g", "TBD", ["e3"], confidence="NEEDS_ANSWER"),
        row(3, "Nutrition Facts values", "panel", "Calories 120, Fat 3g, Salt 1g", ["e5"]),
        row(4, "Storage", "Keep this line", "Some guess", ["e4"], confidence="AI_SUGGESTED"),
    ]
    edits, _ = plan(rows, list(els.values()), doc[0])
    assert modes(edits) == {("e1", "replace"), ("e3", "placeholder"), ("e5", "mark"), ("e4", "mark")}


def test_rejected_rows_and_kept_claims_draw_nothing():
    doc, els = artwork()
    rows = [
        row(1, "Marketing copy", "Crunch all day!", "Snap!", ["e1"], status="REJECTED"),
        row(2, "Claim / mark", "Keep this line", "keep (conflict unresolved)", ["e4"]),
    ]
    assert plan(rows, list(els.values()), doc[0])[0] == []


def test_a_remove_answer_removes():
    doc, els = artwork()
    edits, _ = plan([row(1, "Claim / mark", "Keep this line", "remove", ["e4"])], list(els.values()), doc[0])
    assert modes(edits) == {("e4", "remove")}


def test_rows_on_one_element_share_one_label():
    doc, els = artwork()
    rows = [row(3, "Servings", "8", "TBD", ["e5"]), row(10, "Nutrition Facts values", "x", "TBD", ["e5"])]
    edits, _ = plan(rows, list(els.values()), doc[0])
    assert len(edits) == 1 and edits[0].rows == [3, 10] and edits[0].label.startswith("3, 10:")


def test_ingredient_paragraph_reflows_every_change():
    _, els = artwork()
    rows = [
        row(1, "Ingredients: Butter", "Butter (5%)", "Olive Oil (5%)", ["e2"]),
        row(2, "Ingredients: Sugar", "Sugar", "(remove)", ["e2"]),
        row(3, "Ingredients: add Chia", "(not listed)", "Chia Seeds", ["e2"]),
        row(4, "Ingredients: Honey", "Honey (2%)", "Date Syrup", ["e2"]),
    ]
    text, missed = ingredient_paragraph(els["ingr"], rows)
    assert text == "INGREDIENTS: Oats (60%), Olive Oil (5%), Salt, Chia Seeds."
    assert [r.n for r in missed] == [4]


def test_new_elements_are_reported_not_drawn():
    doc, els = artwork()
    r = row(2, "Net quantity on principal display panel", "(none)", "300 g", [])
    r.location = "Front panel (principal display panel)"
    _, not_drawn = plan([r], list(els.values()), doc[0])
    assert [(n.row, n.why) for n in not_drawn] == [(2, "new element: Front panel (principal display panel)")]


# ----------------------------------------------------------------------------------------------- render


def test_old_text_is_gone_and_neighbours_stay():
    doc, els = artwork()
    rows = [row(1, "Marketing copy", "Crunch all day!", "Snap all day!", ["e1"]),
            row(2, "Ingredients: Butter", "Butter (5%)", "Olive Oil (5%)", ["e2"])]  # fmt: skip
    edits, _ = plan(rows, list(els.values()), doc[0])
    after, reports = render_after(doc.tobytes(), edits, title="")
    text = " ".join(after[0].get_text().split())
    assert "Snap all day!" in text and "Crunch" not in text
    assert "Olive Oil (5%)" in text and "Butter" not in text and "Oats (60%)" in text
    assert "Keep this line" in text and "200 g" in text
    assert all(r.copyfit.status == "FITS" for r in reports)


def test_text_is_never_set_below_the_floor():
    doc, els = artwork()
    long = "NET WT 10.58 OZ (300 g) in a much longer statement than fits"
    edits, _ = plan([row(1, "Net quantity statement", "200 g", long, ["e3"])], list(els.values()), doc[0])
    _, reports = render_after(doc.tobytes(), edits, title="")
    fit = reports[0].copyfit
    assert (
        fit.status == "OVERFLOW" and fit.size >= fit.min_legible and reports[0].size_used >= fit.min_legible
    )
    assert "does not fit" in fit.summary()


def test_shrinks_only_down_to_the_floor():
    doc, els = artwork()
    page = doc[0]
    roomy = check(page, els["copy"].bbox, "Crunch all day and night!", "marketing_copy")
    assert roomy.status in ("FITS", "FITS_SMALLER") and roomy.size >= roomy.min_legible


def test_net_quantity_floor_depends_on_the_pdp_area():
    small, ref, verified = min_legible("net_qty", 20 * 72 * 72)  # 20 sq in
    large, _, _ = min_legible("net_qty", 200 * 72 * 72)
    assert small < large and ref == "21 CFR 101.7(i)" and verified is False
    assert min_legible("unknown_kind")[0] == 6.0


# ------------------------------------------------------------------------------------------------ export


@pytest.mark.parametrize("with_after", [False, True])
def test_export_adds_the_after_page_only_when_given(tmp_path, with_after):
    doc, els = artwork()
    src = tmp_path / "a.pdf"
    doc.save(src)
    rows = [row(1, "Marketing copy", "Crunch all day!", "Snap all day!", ["e1"])]
    image = pymupdf.open(src)[0].get_pixmap(dpi=40).tobytes("jpeg")
    after = (image, ["Row 1 (marketing copy): fits"]) if with_after else None
    data = annotated_pdf(src, rows, [], list(els.values()), finalised=False, after=after)
    out = pymupdf.open(stream=data, filetype="pdf")
    legend = " ".join(p.get_text() for p in out)
    assert (out.page_count == 3) is with_after and ("After mock-up" in legend) is with_after
