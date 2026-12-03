"""Review sessions for the web API, without any web framework: analyse, answer, decide, preview, export, verify.

Everything here calls the same functions as the Streamlit page (esko_brief.ui.state), so the two UIs cannot
drift apart. A session lives in memory; the server keeps the most recent few.
"""

from __future__ import annotations

import threading
import time
import uuid
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path

import pymupdf

from esko_brief.config import Settings
from esko_brief.export.common import PDF_NAME, XLSX_NAME, decision_label, file_name, is_draft, ordered
from esko_brief.export.pdf import annotated_pdf
from esko_brief.export.xlsx import xlsx_bytes
from esko_brief.llm.client import LLMUnavailable
from esko_brief.pipeline import eml
from esko_brief.pipeline.questions import DESIGNER
from esko_brief.preview import mockup
from esko_brief.preview.carton import carton_tree, face_of
from esko_brief.ui import render, state
from esko_brief.verify.checks import VerifyReport, verify
from esko_brief.verify.demo import demo_v2
from esko_brief.verify.report import verify_pdf

MAX_SESSIONS = 12
ZOOM = 1.4  # artwork images: pixels per PDF point
LOCK = threading.RLock()  # one pipeline call at a time: PDF documents are shared inside a session


class RequestError(ValueError):
    """A request the user can fix: a bad file, an empty email, a request not in the offline cache."""


@dataclass
class Session:
    id: str
    analysis: state.Analysis
    artwork: Path
    caption: str
    notes: list[str]
    answers: dict[str, str] = field(default_factory=dict)
    decisions: dict[str, state.Decision] = field(default_factory=dict)
    final: bool = False
    changed: set[str] = field(default_factory=set)
    removed: list[str] = field(default_factory=list)
    images: dict[str, bytes] = field(default_factory=dict)
    preview: tuple | None = None  # (signature, after png, jpeg, Mockup)
    verify: tuple | None = None  # (VerifyReport, pdf bytes, planted)
    used: float = field(default_factory=time.time)


SESSIONS: OrderedDict[str, Session] = OrderedDict()


def _keep(session: Session) -> Session:
    SESSIONS[session.id] = session
    SESSIONS.move_to_end(session.id)
    while len(SESSIONS) > MAX_SESSIONS:
        SESSIONS.popitem(last=False)
    return session


def get(session_id: str) -> Session:
    s = SESSIONS.get(session_id)
    if s is None:
        raise KeyError(session_id)
    s.used = time.time()
    SESSIONS.move_to_end(session_id)
    return s


# ------------------------------------------------------------------------------------------------ analyse


def create(
    kind: str, settings: Settings, *, text: str = "", data: bytes = b"", use_sheet: bool = True
) -> Session:
    """kind: text | eml | markup | sample_eml | sample_markup."""
    sample = Path(settings.data_dir)
    spec = sample / "spec.xlsx"
    spec = spec if spec.exists() else None
    notes: list[str] = []
    with LOCK:
        try:
            if kind in ("text", "sample_text"):
                text = text if kind == "text" else (sample / "email.txt").read_text(encoding="utf-8")
                if not text.strip():
                    raise RequestError("The email is empty.")
                pdf = sample / "artwork.pdf"
                analysis = state.analyze(pdf, spec, text, settings, lambda _: None)
                caption = "Email"
            elif kind in ("eml", "sample_eml"):
                if kind == "sample_eml":
                    data = sample_eml(settings)
                try:
                    message, files = eml.read_eml(data)
                except ValueError as exc:
                    raise RequestError(f"This is not a saved email (.eml): {exc}.") from exc
                if not message.body.strip():
                    raise RequestError("The email has no text.")
                saved = eml.save_attachments(message, files, settings.out_dir / "uploads")
                pdf = saved.get("artwork") or sample / "artwork.pdf"
                sheet = saved.get("content_sheet") or (spec if "artwork" not in saved else None)
                if "artwork" not in saved:
                    notes.append("No single artwork PDF attached: the sample artwork is used.")
                elif "content_sheet" not in saved:
                    notes.append("No content sheet attached: the artwork is not compared with a sheet.")
                analysis = state.analyze(pdf, sheet, message.body, settings, lambda _: None)
                caption = f"Saved email · {message.header_line()}"
                if message.attachments:
                    caption += " · attached: " + ", ".join(a.name for a in message.attachments)
            elif kind in ("markup", "sample_markup"):
                if kind == "sample_markup":
                    data = sample_markup(settings)
                if not data.startswith(b"%PDF"):
                    raise RequestError("This is not a PDF.")
                analysis, pdf, read = state.analyze_markup(
                    data, spec if use_sheet else None, settings, lambda _: None
                )
                caption = (f"Marked-up PDF · {len(read.comments)} comments, {read.by_rule} read by rules, "
                           f"{read.by_model} by the model")  # fmt: skip
                notes += [f"Not understood: {line}" for line in read.email.not_understood]
            else:
                raise RequestError(f"Unknown request kind: {kind}")
        except LLMUnavailable as exc:
            if "OFFLINE" in str(exc):
                raise RequestError("This request is not in the offline cache. Use a sample, or run the app with "
                                   "a Gemini key.") from exc  # fmt: skip
            raise RequestError(f"The model could not read the request: {exc}") from exc
    return _keep(Session(id=uuid.uuid4().hex[:12], analysis=analysis, artwork=Path(pdf), caption=caption,
                         notes=notes))  # fmt: skip


def sample_eml(settings: Settings) -> bytes:
    sample = Path(settings.data_dir)
    files = {"artwork.pdf": (sample / "artwork.pdf").read_bytes()}
    if (sample / "spec.xlsx").exists():
        files["content_sheet.xlsx"] = (sample / "spec.xlsx").read_bytes()
    body = (sample / "email.txt").read_text(encoding="utf-8")
    return eml.build_eml("Brand team <brand@example.com>", "Change request (sample)", body, files)


def sample_markup(settings: Settings) -> bytes:
    from esko_brief.pipeline.markup import demo_markup

    return demo_markup(Path(settings.data_dir) / "artwork.pdf")


# --------------------------------------------------------------------------------------------- the brief


def brief_and_rows(s: Session, settings: Settings):
    brief = state.rebuild(s.analysis, s.answers, settings)
    changed, removed = state.drop_outdated(brief.rows, s.decisions)
    if changed or removed:
        s.changed |= set(changed)
        s.removed = removed
        s.final = False
    return brief, state.apply_decisions(brief.rows, s.decisions)


def answer(s: Session, settings: Settings, question_id: str, value: str | None) -> None:
    with LOCK:
        state.answer_question(s.analysis, s.answers, question_id, value, settings, s.decisions)
        s.final = False


def decide(s: Session, settings: Settings, row_key: str, action: str, value: str | None = None) -> str | None:
    """Returns why the decision was refused, or None."""
    brief = state.rebuild(s.analysis, s.answers, settings)
    row = next((r for r in brief.rows if r.key == row_key), None)
    if row is None:
        raise KeyError(row_key)
    s.final = False
    s.changed.discard(row_key)
    if action == "accept":
        return state.accept(row, value if value is not None else row.new, s.decisions)
    if action == "reject":
        state.reject(row, s.decisions)
    elif action == "defer":
        state.defer(row, s.decisions)
    elif action == "reset":
        s.decisions.pop(row_key, None)
    else:
        raise ValueError(action)
    return None


def accept_certain(s: Session, settings: Settings) -> None:
    brief = state.rebuild(s.analysis, s.answers, settings)
    state.accept_certain(brief.rows, s.decisions)
    s.final = False


def finalise(s: Session, settings: Settings) -> str | None:
    _, rows = brief_and_rows(s, settings)
    waiting = [r.n for r in rows if state.unresolved(r)]
    if waiting:
        return f"{state.plural(len(waiting), 'row')} still need a decision: {', '.join(map(str, waiting))}"
    s.final = True
    return None


def snapshot(s: Session, settings: Settings) -> dict:
    brief, rows = brief_and_rows(s, settings)
    a = s.analysis
    page = a.result.ctx.art_doc[0]
    with LOCK:
        boxes = render.boxes(rows, a.result.elements.elements, page)
    by_row: dict[int, list] = {}
    for n, _conf, box, visible in boxes:
        by_row.setdefault(n, []).append({"bbox": [round(v, 1) for v in box], "visible": visible})
    questions = ordered(brief.questions)
    open_q = [q for q in questions if not q.answer]
    open_rows = [r for r in rows if state.unresolved(r)]
    must = [q for q in brief.questions if q.group == "must_answer"]
    warnings = [f"Row {r.n} changed after your answer; review it again." for r in rows
                if r.key in s.changed and r.status == "PENDING"]  # fmt: skip
    warnings += [
        f"The row '{e}' was removed after your answer; your decision on it was dropped." for e in s.removed
    ]
    return {
        "id": s.id,
        "offline": settings.offline,
        "request": {"caption": s.caption, "text": a.email_text, "notes": s.notes},
        "page": {"width": round(page.rect.width, 1), "height": round(page.rect.height, 1)},
        "metrics": {
            "rows": len(rows),
            "must_open": sum(not q.answer for q in must),
            "must_total": len(must),
            "findings": len(brief.findings),
            "severity": state.severity_counts(brief),
            "untraceable": a.untraceable,
        },
        "questions": [
            {
                "id": q.id,
                "text": q.text,
                "why": q.why,
                "group": q.group,
                "default": q.default,
                "options": [o for o in q.options if o != DESIGNER],
                "numeric": q.numeric,
                "answer": q.answer,
                "problem": q.problem,
                "left_for_designer": q.answer == DESIGNER,
            }  # fmt: skip
            for q in questions
        ],
        "rows": [
            {
                "key": r.key,
                "n": r.n,
                "element": r.element,
                "current": r.current,
                "new": r.new,
                "location": r.location,
                "reason": r.reason,
                "source": r.source,
                "confidence": r.confidence,
                "status": r.status,
                "deferred": r.deferred,
                "decision": decision_label(r),
                "boxes": by_row.get(r.n, []),
            }  # fmt: skip
            for r in rows
        ],
        "progress": {
            "questions_total": len(questions),
            "questions_open": len(open_q),
            "rows_open": len(open_rows),
            "finalised": s.final,
            "can_finalise": not open_rows,
            "can_preview": not open_q,
        },
        "warnings": warnings,
        "findings": [
            {
                "severity": f.severity,
                "title": f.title,
                "explanation": f.explanation,
                "rule": f.rule_ref,
                "verified": f.verified,
                "evidence": [state.evidence_text(a, e) for e in f.evidence],
            }  # fmt: skip
            for f in brief.findings
        ],
        "do_not_change": [
            {"element": k.element, "text": k.text or "(graphic)", "location": k.location}
            for k in brief.do_not_change
        ],  # fmt: skip
        "notes": brief.notes,
    }


# -------------------------------------------------------------------------------------------- images


def artwork_png(s: Session) -> bytes:
    if "artwork" not in s.images:
        with LOCK:
            s.images["artwork"] = render.page_png(s.analysis.result.ctx.art_doc[0], ZOOM)
    return s.images["artwork"]


GUIDE = {
    "replace": "Set the new text",
    "remove": "Remove",
    "placeholder": "Leave a placeholder",
    "mark": "Check by hand",
}


def _tone(report) -> str:
    """The highlight colour family the frontend uses."""
    e = report.edit
    if e.mode == "replace":
        return {"FITS": "ok", "FITS_SMALLER": "tight", "OVERFLOW": "problem"}.get(
            report.copyfit.status if report.copyfit else "FITS", "ok"
        )
    return {"remove": "remove", "placeholder": "open", "mark": "check"}[e.mode]


def preview(s: Session, settings: Settings) -> dict:
    """The before/after mock-up and one designer instruction per highlighted area."""
    _, rows = brief_and_rows(s, settings)
    sig = tuple((r.n, r.new, r.status, r.deferred, r.confidence) for r in rows)
    if s.preview is None or s.preview[0] != sig:
        with LOCK:
            doc, info = mockup.render(s.analysis.result, rows, s.artwork)
            page = doc[0]
            png = page.get_pixmap(matrix=pymupdf.Matrix(ZOOM, ZOOM), alpha=False).tobytes("png")
            jpg = page.get_pixmap(dpi=150, alpha=False).tobytes("jpeg", jpg_quality=85)
            doc.close()
            if "before" not in s.images:
                s.images["before"] = mockup.before_png(s.analysis.result, s.artwork, zoom=ZOOM)
        s.preview = (sig, png, jpg, info)
    _, _, _, info = s.preview
    by_n = {r.n: r for r in rows}
    items = []
    for k, rep in enumerate(sorted(info.reports, key=lambda r: min(r.edit.rows)), 1):
        e = rep.edit
        first = by_n.get(min(e.rows))
        fit = rep.copyfit
        items.append({
            "id": k, "rows": e.rows, "mode": e.mode, "tone": _tone(rep), "bbox": [round(v, 1) for v in e.bbox],
            "action": GUIDE[e.mode], "element": first.element if first else e.kind.replace("_", " "),
            "current": first.current if first else "", "new": e.text or (first.new if first else ""),
            "label": e.label, "note": e.note,
            "fit": None if fit is None else {
                "status": fit.status, "summary": fit.summary(), "size": fit.size, "original_size": fit.original_size,
                "font": fit.font, "fallback": fit.font_fallback, "floor": fit.min_legible, "rule": fit.rule_ref,
            },
        })  # fmt: skip
    carton = carton_tree(s.analysis.result.model.panels)
    for item in items:
        item["face"] = face_of(carton["nodes"], item["bbox"]) if carton["ok"] else None
    return {
        "items": items,
        "carton": carton,
        "not_drawn": [{"row": n.row, "element": n.element, "why": n.why} for n in info.not_drawn],
        "warnings": info.warnings(),
        "page": {
            "width": round(s.analysis.result.ctx.art_doc[0].rect.width, 1),
            "height": round(s.analysis.result.ctx.art_doc[0].rect.height, 1),
        },  # fmt: skip
    }


def preview_image(s: Session, which: str) -> bytes:
    if which == "before":
        return s.images["before"]
    return s.preview[1]


# ------------------------------------------------------------------------------------------- exports


def export(s: Session, settings: Settings, what: str) -> tuple[bytes, str, str]:
    brief, rows = brief_and_rows(s, settings)
    draft = is_draft(rows, s.final)
    a = s.analysis
    with LOCK:
        if what == "pdf":
            preview(s, settings)
            _, _, jpg, info = s.preview
            data = annotated_pdf(s.artwork, rows, brief.questions, a.result.elements.elements, finalised=s.final,
                                 after=(jpg, info.lines()))  # fmt: skip
            return data, file_name(PDF_NAME, "pdf", draft), "application/pdf"
        data = xlsx_bytes(brief, rows, finalised=s.final, describe=lambda e: state.evidence_text(a, e))
    return (
        data,
        file_name(XLSX_NAME, "xlsx", draft),
        ("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
    )


# -------------------------------------------------------------------------------------------- verify


def run_verify(s: Session, settings: Settings, v2: bytes | None) -> dict:
    brief, rows = brief_and_rows(s, settings)
    a = s.analysis
    with LOCK:
        if v2 is None:
            v2, planted = demo_v2(a.result, rows, s.artwork)
        else:
            if not v2.startswith(b"%PDF"):
                raise RequestError("Version 2 must be a PDF.")
            planted = []
        report = verify(
            s.artwork, v2, rows, brief.do_not_change, a.result.elements.elements, a.result.model.panels
        )
        s.verify = (report, verify_pdf(v2, report), planted)
    return verify_json(report, planted, rows, a)


def verify_json(report: VerifyReport, planted: list[str], rows, analysis) -> dict:
    kinds = {e.id: e.kind for e in analysis.result.elements.elements}
    open_net = any(c.status == "NOT_CHECKED" and c.row is not None and any(
        kinds.get(i) == "net_qty" for r in rows if r.n == c.row for i in r.element_ids) for c in report.checks)  # fmt: skip
    return {
        "headline": report.headline(),
        "counts": report.counts(),
        "same_page_size": report.same_page_size,
        "planted": planted,
        "net_weight_open": bool(planted) and open_net,
        "checks": [c.model_dump() for c in report.checks],
    }
