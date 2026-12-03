"""Exports on the synthetic brief and a synthetic PDF with a shifted crop box. No network."""

import hashlib
import io

import pymupdf
import pytest
from openpyxl import load_workbook
from test_brief import brief, pack

from esko_brief.export.boxes import targets
from esko_brief.export.common import PDF_NAME, file_name, is_draft, plain_location
from esko_brief.export.pdf import annotated_pdf, misplaced
from esko_brief.export.xlsx import xlsx_bytes
from esko_brief.text_norm import words
from esko_brief.ui import state


@pytest.fixture
def case(tmp_path):
    """(pdf path, rows, brief, elements): each element's text drawn where its box says it is."""
    doc = pymupdf.open()
    page = doc.new_page(width=900, height=700)
    page.set_mediabox(pymupdf.Rect(-300, -200, 600, 500))
    elements = pack().elements.elements
    for k, element in enumerate(elements):
        y = 40 + 60 * k
        page.insert_text((50, y), element.text.replace("\n", " "), fontsize=10)
        element.union_bbox = element.bbox = (45, y - 14, 400, y + 6)
    elements[1].visible = False
    path = tmp_path / "art.pdf"
    doc.save(path)
    with pymupdf.open(path) as saved:
        assert saved[0].cropbox.x0 != 0
    made = brief()
    rows = [r.model_copy() for r in made.rows]
    # one row on two elements, and one rejected row that is on the artwork
    boxed = [r for r in rows if r.element_ids]
    boxed[0].element_ids = ["e3", "e4"]
    boxed[1].status = "REJECTED"
    return path, rows, made, elements


def annotations(data):
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        return [(a.info["title"], a.border["dashes"], a.info["content"]) for a in doc[0].annots()]


def legend(data):
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        return "\n".join(doc[i].get_text() for i in range(1, doc.page_count))


def decided(rows):
    return [r.model_copy(update={"status": "ACCEPTED"}) if r.status == "PENDING" else r for r in rows]


def test_one_annotation_per_element_of_rows_that_are_not_rejected(case):
    path, rows, made, elements = case
    before = hashlib.sha256(path.read_bytes()).hexdigest()
    data = annotated_pdf(path, rows, made.questions, elements, finalised=False)
    assert hashlib.sha256(path.read_bytes()).hexdigest() == before
    found = annotations(data)
    known = {e.id for e in elements}
    expected = sum(len([i for i in r.element_ids if i in known]) for r in rows if r.status != "REJECTED")
    assert len(found) == expected == len(targets(rows, elements))
    first = next(r for r in rows if r.element_ids)
    assert [t for t, _, _ in found].count(f"Row {first.n}") == 2
    for field in ("Element:", "Current:", "New:", "Decision:", "Reason:", "Source:"):
        assert all(field in content for _, _, content in found)


def test_boxes_land_on_their_text_with_a_shifted_crop_box(case):
    path, rows, made, elements = case
    data = annotated_pdf(path, rows, made.questions, elements, finalised=False)
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        page = doc[0]
        with pymupdf.open(path) as original:
            expected = targets(rows, elements, original[0])
        for annot, (row, element, _, narrowed) in zip(page.annots(), expected, strict=True):
            text = row.current if narrowed else element.text
            assert set(words(text)) <= set(words(page.get_textbox(annot.rect)))
            assert annot.has_popup and not annot.is_open
    assert misplaced(data, path, rows, elements) == (len(expected), [])
    moved = [e.model_copy(update={"union_bbox": (500, 600, 560, 620)}) for e in elements]
    assert misplaced(data, path, rows, moved)[1]


def test_hidden_elements_are_dashed(case):
    path, rows, made, elements = case
    found = annotations(annotated_pdf(path, rows, made.questions, elements, finalised=False))
    dashed = [bool(d) for _, d, _ in found]
    assert dashed == [not e.visible for _, e, *_ in targets(rows, elements)] and any(dashed)


def test_legend_page_lists_rows_and_open_questions(case):
    path, rows, made, elements = case
    data = annotated_pdf(path, rows, made.questions, elements, finalised=False)
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        assert doc.page_count >= 2
    text = legend(data)
    for expected in ("Current -> New", "Rows not on the artwork", "Open questions", "Rejected"):
        assert expected in text
    assert "?" not in text.split("Rows not on")[0].split("Current -> New")[0]


def test_draft_only_when_not_finalised_or_pending(case):
    path, rows, made, elements = case
    done = decided(rows)
    assert is_draft(rows, True) and is_draft(done, False) and not is_draft(done, True)
    assert file_name(PDF_NAME, "pdf", True).endswith("_DRAFT.pdf")
    assert "DRAFT" not in file_name(PDF_NAME, "pdf", False)
    for these, finalised, draft in ((rows, True, True), (done, False, True), (done, True, False)):
        data = annotated_pdf(path, these, made.questions, elements, finalised=finalised)
        assert ("DRAFT - not finalised" in legend(data)) is draft
        book = load_workbook(io.BytesIO(xlsx_bytes(made, these, finalised=finalised)))
        assert all(("DRAFT" in (ws.oddHeader.center.text or "")) is draft for ws in book)


def test_xlsx_is_text_except_the_row_number(case):
    _, rows, made, _ = case
    rows[0] = rows[0].model_copy(update={"current": "012345678905", "new": "=1+1", "status": "EDITED"})
    book = load_workbook(io.BytesIO(xlsx_bytes(made, rows, finalised=False)))
    assert book.sheetnames == ["Brief", "Do not change", "Questions and answers", "Pre-existing issues"]
    sheet = book["Brief"]
    upc, formula = sheet["D2"], sheet["E2"]
    assert (upc.value, upc.data_type, upc.number_format) == ("012345678905", "s", "@")
    assert (formula.value, formula.data_type) == ("=1+1", "s")
    assert sheet["J2"].value == "yes" and sheet["I2"].value == state.decision_label(rows[0])
    for ws in book:
        assert ws.freeze_panes == "A2" and ws.auto_filter.ref
        numbers = ws["A"][1:] if ws.title == "Brief" else ()
        assert all(isinstance(c.value, int) for c in numbers)
        assert all(isinstance(c.value, str | None) for row in ws.iter_rows() for c in row if c not in numbers)
        assert not any("(e" in str(c.value) for row in ws.iter_rows() for c in row)


def test_questions_are_typed_and_must_answer_comes_first(case):
    _, rows, made, _ = case
    sheet = load_workbook(io.BytesIO(xlsx_bytes(made, rows, finalised=False)))["Questions and answers"]
    types = [c.value for c in sheet["B"][1:]]
    assert sheet["B1"].value == "Type" and set(types) <= {"Must answer", "Confirm default"}
    assert types == sorted(types, key=["Must answer", "Confirm default"].index)
    assert plain_location("Back panel (e018)") == "Back panel"
    assert plain_location("Front panel (principal display panel)") == "Front panel (principal display panel)"
