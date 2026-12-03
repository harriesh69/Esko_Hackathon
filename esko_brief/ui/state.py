"""What the UI does with the pipeline, without Streamlit: analyse, rebuild, and the user's row decisions."""

from __future__ import annotations

import hashlib
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from esko_brief.config import Settings
from esko_brief.export.common import decision_label
from esko_brief.llm.client import LLMClient
from esko_brief.pipeline.brief_builder import Brief, build_brief
from esko_brief.pipeline.classify import ClassifyResult, classify
from esko_brief.pipeline.email_parser import EmailResult, parse_email
from esko_brief.pipeline.impact_engine import BriefRow
from esko_brief.pipeline.markup import MarkupResult, clean_artwork, read_markup
from esko_brief.pipeline.number_check import untraceable_numbers
from esko_brief.pipeline.pack_cache import build_pack_cached
from esko_brief.pipeline.questions import DESIGNER

__all__ = ["decision_label"]  # the UI reads it from here

STEPS = ("Extracting layers", "Classifying elements", "Reading the email", "Computing impacts and auditing")


@dataclass
class Analysis:
    result: ClassifyResult
    email: EmailResult
    email_text: str
    brief: Brief  # without any answer
    untraceable: list[str]


@dataclass
class Decision:
    base: str  # the proposed value the user was looking at
    status: str  # ACCEPTED | EDITED | REJECTED
    new: str | None = None  # the user's own value
    deferred: bool = False
    element: str = ""


def analyze(
    pdf: Path, spec: Path | None, email_text: str, settings: Settings, progress: Callable[[str], None]
) -> Analysis:
    client = LLMClient(settings)
    progress(STEPS[0])
    build_pack_cached(pdf, spec)
    progress(STEPS[1])
    result = classify(pdf, spec, llm=client)
    progress(STEPS[2])
    email = parse_email(email_text, client)
    progress(STEPS[3])
    brief = build_brief(result, email, client)
    return Analysis(result, email, email_text, brief, untraceable_numbers(brief, result, email_text))


def analyze_markup(
    markup_pdf: bytes, spec: Path | None, settings: Settings, progress: Callable[[str], None]
) -> tuple[Analysis, Path, MarkupResult]:
    """A marked-up artwork: the comments are the request; the artwork without its comments is analysed.

    Returns the analysis, the clean artwork's path (for previews and exports) and what was read."""
    client = LLMClient(settings)
    clean = clean_artwork(markup_pdf)
    folder = settings.out_dir / "uploads" / hashlib.sha256(markup_pdf).hexdigest()[:16]
    folder.mkdir(parents=True, exist_ok=True)
    pdf = folder / "artwork_without_comments.pdf"
    pdf.write_bytes(clean)
    progress(STEPS[0])
    build_pack_cached(pdf, spec)
    progress(STEPS[1])
    result = classify(pdf, spec, llm=client)
    progress("Reading the comments")
    markup = read_markup(markup_pdf, result.elements.elements, client)
    progress(STEPS[3])
    brief = build_brief(result, markup.email, client)
    analysis = Analysis(
        result, markup.email, markup.text, brief, untraceable_numbers(brief, result, markup.text)
    )
    return analysis, pdf, markup


def rebuild(analysis: Analysis, answers: dict[str, str], settings: Settings) -> Brief:
    """The brief with answers applied. Reads the LLM cache only: answering never makes a call."""
    if not answers:
        return analysis.brief
    offline = LLMClient(settings.model_copy(update={"offline": True}))
    return build_brief(analysis.result, analysis.email, offline, answers)


# ------------------------------------------------------------------------------------------- row decisions


def apply_decisions(rows: list[BriefRow], decisions: dict[str, Decision]) -> list[BriefRow]:
    """Copies of the rows with the decisions applied. A decision about an outdated value is ignored."""
    out = []
    for row in rows:
        d = decisions.get(row.key)
        if d is None or d.base != row.new:
            out.append(row.model_copy())
            continue
        update = {"status": d.status, "deferred": row.deferred or d.deferred}
        source = row.source
        if d.new is not None:
            update["new"] = d.new
            source += "; edited by user"
        if d.deferred:
            source += "; left for the designer to confirm"
        out.append(row.model_copy(update={**update, "source": source}))
    return out


def drop_outdated(rows: list[BriefRow], decisions: dict[str, Decision]) -> tuple[list[str], list[str]]:
    """Forget decisions about rows that changed or vanished: (keys of changed rows, names of removed ones)."""
    by_key = {r.key: r for r in rows}
    changed, removed = [], []
    for key, d in list(decisions.items()):
        row = by_key.get(key)
        if row is not None and row.new == d.base:
            continue
        del decisions[key]
        if row is None:
            removed.append(d.element)
        else:
            changed.append(key)
    return changed, removed


def unresolved(row: BriefRow) -> bool:
    """Blocks finalising. Every row needs its own decision; answering a question is not one."""
    return row.status == "PENDING"


def plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def accept(row: BriefRow, value: str, decisions: dict[str, Decision]) -> str | None:
    """Accept the row as shown, or as edited. `row` is the undecided row. Returns why it was refused."""
    value = value.strip()
    previous = decisions.get(row.key)
    kept = previous.new if previous and previous.base == row.new else None
    if not value:
        return "The new value is empty."
    if value != row.new:
        decisions[row.key] = Decision(row.new, "EDITED", new=value, element=row.element)
    elif row.confidence == "NEEDS_ANSWER" and not row.deferred and kept is None:
        return "This row is still open: answer its question, type a value, or leave it for the designer."
    else:
        decisions[row.key] = Decision(row.new, "ACCEPTED", element=row.element)
    return None


def reject(row: BriefRow, decisions: dict[str, Decision]) -> None:
    decisions[row.key] = Decision(row.new, "REJECTED", element=row.element)


def defer(row: BriefRow, decisions: dict[str, Decision]) -> None:
    decisions[row.key] = Decision(row.new, "ACCEPTED", deferred=True, element=row.element)


def answer_question(
    analysis: Analysis,
    answers: dict[str, str],
    qid: str,
    value: str | None,
    settings: Settings,
    decisions: dict[str, Decision],
) -> None:
    """Store or clear (None) an answer.

    An answer is not a row decision, with one exception: "leave for designer" marks every row linked to the
    question as left for the designer. Changing that answer takes those marks away again.
    """
    if answers.get(qid) == DESIGNER and value != DESIGNER:
        for row in linked_rows(rebuild(analysis, answers, settings), qid):
            if (d := decisions.get(row.key)) and d.deferred:
                del decisions[row.key]
    if value is None:
        answers.pop(qid, None)
        return
    answers[qid] = value
    if value == DESIGNER:
        for row in linked_rows(rebuild(analysis, answers, settings), qid):
            defer(row, decisions)


def linked_rows(brief: Brief, qid: str) -> list[BriefRow]:
    keys = next((q.blocks for q in brief.questions if q.id == qid), [])
    return [r for r in brief.rows if r.key in keys]


def accept_certain(rows: list[BriefRow], decisions: dict[str, Decision]) -> None:
    """Accept every CERTAIN row that has no decision yet."""
    for row in rows:
        d = decisions.get(row.key)
        if row.confidence == "CERTAIN" and (d is None or d.base != row.new):
            decisions[row.key] = Decision(row.new, "ACCEPTED", element=row.element)


def severity_counts(brief: Brief) -> str:
    counts = Counter(f.severity for f in brief.findings)
    return ", ".join(f"{counts[s]} {s.lower()}" for s in ("ERROR", "WARNING", "REVIEW") if counts[s])


def evidence_text(analysis: Analysis, evidence: str) -> str:
    """An evidence id in words: element text and panel, content-sheet field, or panel."""
    for e in analysis.result.elements.elements:
        if e.id == evidence:
            text = " ".join((e.text or e.identified_as or e.kind).split())
            hidden = "" if e.visible else ", hidden"
            return f"{e.panel_name}{hidden}: {text[:120]}"
    kind, _, name = evidence.partition(":")
    if kind == "spec":
        return f"Content sheet: {name.replace('_', ' ')}"
    if kind == "panel":
        return next((f"Panel: {p.name}" for p in analysis.result.model.panels if p.id == name), evidence)
    return evidence
