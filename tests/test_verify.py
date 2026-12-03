"""Verify mode on synthetic version 1 / version 2 pairs: every outcome, and no false alarms."""

import pymupdf

from esko_brief.model.elements import LogicalElement
from esko_brief.pipeline.brief_builder import Keep
from esko_brief.pipeline.impact_engine import BriefRow
from esko_brief.verify.checks import _gtin, verify
from esko_brief.verify.report import verify_pdf

TEXTS = {"copy": (20, 40, "Crunch all day"), "net": (20, 80, "200 g"), "keep": (20, 120, "Store in a dry place"),
         "label": (200, 80, "Back panel Orientation")}  # fmt: skip


def page_pdf(texts: dict[str, tuple[float, float, str]]) -> bytes:
    doc = pymupdf.open()
    page = doc.new_page(width=400, height=200)
    for x, y, text in texts.values():
        page.insert_text((x, y), text, fontsize=11)
    return doc.tobytes()


def elements() -> list[LogicalElement]:
    page = pymupdf.open(stream=page_pdf(TEXTS), filetype="pdf")[0]
    kinds = {"copy": "marketing_copy", "net": "net_qty", "keep": "storage", "label": "dieline_label"}
    out = []
    for key, (_, _, text) in TEXTS.items():
        box = page.search_for(text)[0]
        out.append(LogicalElement(id=key, kind=kinds[key], confidence="RULE", text=text, bbox=tuple(box),
                                  union_bbox=tuple(box), panel_id="p", panel_name="back"))  # fmt: skip
    return out


def row(n, element, current, new, ids, **kw):
    return BriefRow(n=n, key=f"k{n}", element=element, current=current, new=new, location="Back panel",
                    reason="r", source="s", confidence="CERTAIN", element_ids=ids, **kw)  # fmt: skip


ROWS = [row(1, "Marketing copy", "Crunch all day", "Snap all night", ["copy"]),
        row(2, "Net quantity statement", "200 g", "300 g", ["net"])]  # fmt: skip
KEEP = [Keep(element_id="keep", element="storage", text="Store in a dry place", location="Back panel")]


def run(v2_texts: dict, rows=ROWS):
    return verify(page_pdf(TEXTS), page_pdf(v2_texts), rows, KEEP, elements())


def status(report, what):
    return [c.status for c in report.checks if c.what == what]


def test_a_correct_version_2_passes():
    r = run({**TEXTS, "copy": (20, 40, "Snap all night"), "net": (20, 80, "300 g")})
    assert r.counts()["FAIL"] == 0 and r.counts()["WARN"] == 0 and r.headline().startswith("MATCHES")


def test_version_1_against_itself_fails_every_change():
    r = run(TEXTS)
    assert (
        status(r, "row 1") == ["FAIL"]
        and status(r, "row 2") == ["FAIL"]
        and status(r, "do not change") == ["PASS"]
    )


def test_new_value_added_but_old_left():
    r = run({**TEXTS, "copy": (20, 40, "Crunch all day Snap all night"), "net": (20, 80, "300 g")})
    bad = next(c for c in r.checks if c.what == "row 1")
    assert bad.status == "FAIL" and "old one is still printed" in bad.found


def test_new_value_in_the_wrong_place_is_a_warning():
    r = run({**TEXTS, "copy": (20, 40, "Snap all night"), "net": (250, 180, "300 g")})
    assert status(r, "row 2") == ["WARN"]


def test_a_changed_keep_line_and_an_unexpected_line_fail():
    v2 = {**TEXTS, "copy": (20, 40, "Snap all night"), "net": (20, 80, "300 g"),
          "keep": (20, 120, "Store in a dark place"), "extra": (20, 170, "Now with more crunch")}  # fmt: skip
    r = run(v2)
    assert status(r, "do not change") == ["FAIL"] and status(r, "unexpected change") == ["FAIL"]
    assert next(c for c in r.checks if c.what == "unexpected change").found == "Now with more crunch"


def test_rewrapped_and_reordered_text_is_not_a_change():
    v2 = {**TEXTS, "copy": (20, 40, "Snap all night"), "net": (20, 80, "300 g"),
          "keep": (20, 120, "Store in a"), "keep2": (20, 132, "dry place")}  # fmt: skip
    assert run(v2).counts()["FAIL"] == 0


def test_cut_dieline_label_words_are_ignored():
    v2 = {**TEXTS, "copy": (20, 40, "Snap all night"), "net": (20, 80, "300 g"), "label": (260, 80, "tation")}
    assert run(v2).counts()["FAIL"] == 0


def test_rejected_and_open_rows_are_not_failed():
    rows = [row(1, "Marketing copy", "Crunch all day", "Snap all night", ["copy"], status="REJECTED"),
            row(2, "Net quantity statement", "200 g", "TBD: designer to confirm", ["net"], deferred=True)]  # fmt: skip
    r = run(TEXTS, rows)
    assert status(r, "row 1") == [] and status(r, "row 2") == ["NOT_CHECKED"] and r.counts()["FAIL"] == 0


def test_removed_text():
    rows = [row(1, "Claim / mark", "Crunch all day", "remove", ["copy"])]
    assert status(run({k: v for k, v in TEXTS.items() if k != "copy"}, rows), "row 1") == ["PASS"]
    assert status(run(TEXTS, rows), "row 1") == ["FAIL"]


def test_upc_and_ean_spellings_match():
    assert _gtin("0120000000036") == _gtin("1 20000 00003 6")


def test_report_pdf_has_boxes_and_a_results_page():
    v2 = page_pdf({**TEXTS, "copy": (20, 40, "Snap all night")})
    report = run({**TEXTS, "copy": (20, 40, "Snap all night")})
    doc = pymupdf.open(stream=verify_pdf(v2, report), filetype="pdf")
    assert doc.page_count == 2 and len(list(doc[0].annots())) == len([c for c in report.checks if c.bbox])
    assert "NOT READY" in doc[1].get_text()
