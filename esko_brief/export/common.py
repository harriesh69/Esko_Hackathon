"""What both exports and the UI share: DRAFT status, decision wording, colours, file names."""

from __future__ import annotations

import re

from esko_brief.pipeline.impact_engine import BriefRow
from esko_brief.pipeline.questions import Question

COLOURS = {"CERTAIN": (21, 128, 61), "AI_SUGGESTED": (29, 78, 216), "NEEDS_ANSWER": (194, 65, 12)}
CONFIDENCE_LABELS = {"CERTAIN": "Certain", "AI_SUGGESTED": "AI suggested", "NEEDS_ANSWER": "Needs answer"}
DRAFT_LABEL = "DRAFT – not finalised"
PDF_NAME = "brief_annotated"
XLSX_NAME = "revision_brief"
QUESTION_TYPES = {"must_answer": "Must answer", "confirm_default": "Confirm default"}  # in this order


def is_draft(rows: list[BriefRow], finalised: bool) -> bool:
    """The one definition of DRAFT: Finalize not clicked, or any row still pending."""
    return not finalised or any(r.status == "PENDING" for r in rows)


def file_name(stem: str, suffix: str, draft: bool) -> str:
    return f"{stem}{'_DRAFT' if draft else ''}.{suffix}"


def decision_label(row: BriefRow) -> str:
    if row.status in ("ACCEPTED", "EDITED") and row.deferred:
        return "Left for designer"
    return row.status.capitalize()


def ordered(questions: list[Question]) -> list[Question]:
    """Must-answer questions first, then the defaults to confirm."""
    order = list(QUESTION_TYPES)
    return sorted(questions, key=lambda q: order.index(q.group))


def plain_location(location: str) -> str:
    """Without the internal element ids, which mean nothing to a reader of an export."""
    return re.sub(r"\s*\(e\d+(?:, *e\d+)*\)", "", location)
