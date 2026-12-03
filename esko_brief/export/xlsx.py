"""The brief as a workbook. Every cell but the row number is text, so Excel converts no codes or percentages."""

from __future__ import annotations

import io
from collections.abc import Callable

from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Font

from esko_brief.export.common import (
    CONFIDENCE_LABELS,
    DRAFT_LABEL,
    QUESTION_TYPES,
    decision_label,
    is_draft,
    ordered,
    plain_location,
)
from esko_brief.pipeline.brief_builder import Brief
from esko_brief.pipeline.impact_engine import BriefRow
from esko_brief.pipeline.questions import DESIGNER


def _sheet(wb: Workbook, title: str, columns: dict[str, int], rows: list[list], note: str = "") -> None:
    ws = wb.create_sheet(title)
    for r, values in enumerate([list(columns), *rows], start=1):
        for c, value in enumerate(values, start=1):
            if isinstance(value, int):  # only the row number
                cell = ws.cell(r, c, value)
            else:
                cell = ws.cell(r, c, ILLEGAL_CHARACTERS_RE.sub("", str(value)))
                cell.data_type = "s"  # also keeps a leading "=" from becoming a formula
                cell.number_format = "@"
            cell.alignment = Alignment(wrap_text=True, vertical="top")
            if r == 1:
                cell.font = Font(bold=True)
    for index, width in enumerate(columns.values()):
        ws.column_dimensions[ws.cell(1, index + 1).column_letter].width = width
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions
    if note:
        # in the print header, so the header row stays row 1
        ws.oddHeader.center.text = note


def xlsx_bytes(
    brief: Brief,
    rows: list[BriefRow],
    *,
    finalised: bool,
    describe: Callable[[str], str] = str,
) -> bytes:
    """`rows` carry the user's decisions; `describe` puts a finding's evidence id into words."""
    wb = Workbook()
    wb.remove(wb.active)
    note = DRAFT_LABEL if is_draft(rows, finalised) else ""
    _sheet(
        wb,
        "Brief",
        {"#": 5, "Confidence": 14, "Element": 24, "Current": 40, "New": 40, "Location": 24,
         "Reason": 60, "Source": 50, "Decision": 18, "Edited": 8},
        [
            [r.n, CONFIDENCE_LABELS[r.confidence], r.element, r.current, r.new, plain_location(r.location), r.reason,
             r.source, decision_label(r), "yes" if r.status == "EDITED" else ""]
            for r in rows
        ],
        note,
    )  # fmt: skip
    _sheet(
        wb,
        "Do not change",
        {"Element": 22, "Text": 70, "Location": 30, "Note": 30},
        [[k.element, k.text or "(graphic)", plain_location(k.location), k.note] for k in brief.do_not_change],
        note,
    )
    _sheet(
        wb,
        "Questions and answers",
        {"Question": 70, "Type": 18, "Why": 60, "Answer": 30, "Rows": 12},
        [
            [
                q.text,
                QUESTION_TYPES[q.group],
                q.why,
                "Left for designer" if q.answer == DESIGNER else q.answer or "(open)",
                ", ".join(str(r.n) for r in rows if r.key in q.blocks),
            ]
            for q in ordered(brief.questions)
        ],
        note,
    )
    _sheet(
        wb,
        "Pre-existing issues",
        {"Severity": 10, "Issue": 45, "Explanation": 70, "Rule": 28, "Evidence": 70},
        [
            [
                f.severity,
                f.title,
                f.explanation,
                f"{f.rule_ref} ({'verified' if f.verified else 'unverified'})" if f.rule_ref else "",
                "\n".join(describe(e) for e in f.evidence),
            ]
            for f in brief.findings
        ],
        note,
    )
    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()
