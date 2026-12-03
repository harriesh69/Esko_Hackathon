"""Email + analysed pack + answers -> Brief (rows, questions, do-not-change list)."""

from __future__ import annotations

from pydantic import BaseModel

from esko_brief.llm.client import LLMClient
from esko_brief.pipeline.auditor import Finding, audit
from esko_brief.pipeline.classify import ClassifyResult
from esko_brief.pipeline.email_parser import EmailResult, parse_email
from esko_brief.pipeline.impact_engine import BriefRow, Engine
from esko_brief.pipeline.proposer import propose
from esko_brief.pipeline.questions import DESIGNER, Question, Questions


class Keep(BaseModel):
    element_id: str
    element: str
    text: str
    location: str
    note: str = ""


class Brief(BaseModel):
    rows: list[BriefRow]
    questions: list[Question]
    do_not_change: list[Keep]
    findings: list[Finding]
    email: EmailResult
    notes: list[str]


def do_not_change(result: ClassifyResult, rows: list[BriefRow], findings: list[Finding]) -> list[Keep]:
    changing = {i for r in rows for i in r.element_ids}
    out = []
    for e in result.elements.elements:
        if not e.visible or e.id in changing or e.kind in ("dieline_label", "decorative"):
            continue
        open_ids = [f.id for f in findings if e.id in f.evidence]
        out.append(
            Keep(
                element_id=e.id,
                element=e.kind.replace("_", " "),
                text=" ".join((e.text or e.identified_as or "").split())[:80],
                location=str(e.panel_name),
                note=f"pending review: {', '.join(open_ids)}" if open_ids else "",
            )
        )
    return out


def build_brief(
    result: ClassifyResult, email: EmailResult, client: LLMClient | None, answers: dict | None = None
) -> Brief:
    """Pure for a given (result, email, answers); the optional LLM pass is cached."""
    questions = Questions(answers)
    rows = Engine(result.model, result.elements, result.spec, email.changes, questions).run()
    notes: list[str] = []
    if client is not None:
        extra, notes = propose(result.elements, email.changes, rows, client)
        for r in extra:
            r.n = len(rows) + 1
            rows.append(r)
    for k, r in enumerate(email.rejected, start=1):
        qid = f"rejected.{k}"
        answer = questions.ask(
            qid,
            f'Please check this line, the reading of it was rejected: "{r.email_quote}". What should change?',
            r.reason,
        )
        if answer:
            questions.blocks(qid, qid)
            rows.append(
                BriefRow(
                    n=len(rows) + 1,
                    key=qid,
                    element="As described",
                    current="(see artwork)",
                    new="TBD: designer to confirm" if answer == DESIGNER else answer,
                    location="To be located",
                    reason="Entered by the user for a line the tool could not read reliably.",
                    source=f'Email: "{r.email_quote}"; user answer {qid} = {answer}',
                    confidence="NEEDS_ANSWER" if answer == DESIGNER else "CERTAIN",
                    deferred=answer == DESIGNER,
                    question_ids=[qid],
                )
            )
    notes += [f'retracted in the email and ignored: "{line}"' for line in email.retracted]
    for k, line in enumerate(email.not_understood, start=1):
        notes.append(f'email line {k} produced no change: "{line}"')
    findings = audit(result.model, result.elements, result.spec, result.diff)
    return Brief(
        rows=rows,
        questions=list(questions.items.values()),
        do_not_change=do_not_change(result, rows, findings),
        findings=findings,
        email=email,
        notes=notes,
    )


def brief_from_text(
    result: ClassifyResult, email_text: str, client: LLMClient, answers: dict | None = None
) -> Brief:
    return build_brief(result, parse_email(email_text, client), client, answers)
