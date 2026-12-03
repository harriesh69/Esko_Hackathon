"""Streamlit page: request -> questions -> reviewed brief -> before/after -> verify version 2.

The request is an email (typed, or a saved .eml with its attachments) or a marked-up artwork PDF.
Run: `make dev`, or `make demo` for OFFLINE=1. The API key is never read or shown here.
"""

from __future__ import annotations

import hashlib
import html
from pathlib import Path

import pymupdf
import streamlit as st

from esko_brief.config import get_settings
from esko_brief.export.common import PDF_NAME, XLSX_NAME, file_name, is_draft
from esko_brief.export.pdf import annotated_pdf
from esko_brief.export.xlsx import xlsx_bytes
from esko_brief.llm.client import LLMUnavailable
from esko_brief.pipeline import eml
from esko_brief.pipeline.markup import demo_markup
from esko_brief.pipeline.questions import DESIGNER
from esko_brief.preview import mockup
from esko_brief.ui import render, state
from esko_brief.verify.checks import verify
from esko_brief.verify.demo import demo_v2
from esko_brief.verify.report import verify_pdf

CONFIDENCE = {"CERTAIN": "🟢 Certain", "AI_SUGGESTED": "🔵 AI suggested", "NEEDS_ANSWER": "🟠 Needs answer"}
SOURCES = ("Email text", "Saved email (.eml)", "Marked-up PDF")
DECISION = {"Pending": "⏳ Pending", "Accepted": "✅ Accepted", "Edited": "✏️ Edited", "Rejected": "✖️ Rejected",
            "Left for designer": "➜ Left for designer"}  # fmt: skip
VIEWS = ("Revision brief", "Before / after", "Verify version 2")
STATUS = {"FAIL": "🔴 Fail", "WARN": "🟠 Check", "PASS": "🟢 Pass", "NOT_CHECKED": "⚪ Not checked"}

settings = get_settings()
ss = st.session_state


def sample(name: str) -> Path:
    return Path(settings.data_dir) / name


def reset() -> None:
    for key in ("analysis", "answers", "decisions", "selected", "final", "notice", "changed", "removed",
                "error", "cache_miss", "verify", "mock", "before_png", "request_notes", "exports", "view"):  # fmt: skip
        ss.pop(key, None)


def _sample_spec() -> Path | None:
    spec = sample("spec.xlsx")
    return spec if spec.exists() else None


@st.cache_data(show_spinner=False)
def sample_eml() -> bytes:
    """The sample request as a saved email, with the artwork and content sheet attached."""
    files = {"artwork.pdf": sample("artwork.pdf").read_bytes()}
    if _sample_spec():
        files["content_sheet.xlsx"] = sample("spec.xlsx").read_bytes()
    body = sample("email.txt").read_text(encoding="utf-8")
    return eml.build_eml("Brand team <brand@example.com>", "Change request (sample)", body, files)


@st.cache_data(show_spinner=False)
def sample_markup() -> bytes:
    return demo_markup(sample("artwork.pdf"))


def current_request() -> tuple[tuple, str, object] | None:
    """(identity, kind, payload) of the request on screen; None when there is nothing to analyse."""
    source = ss.get("source", SOURCES[0])
    if source == SOURCES[0]:
        text = ss.get("email_text", "")
        return (("text", text), "text", text) if text.strip() else None
    if source == SOURCES[1]:
        f = ss.get("eml_file")
        if f is None:
            return None
        data = f.getvalue()
        return ("eml", hashlib.sha256(data).hexdigest()), "eml", data
    f = ss.get("markup_file")
    data = sample_markup() if ss.get("markup_demo") else (f.getvalue() if f is not None else None)
    if data is None:
        return None
    return ("markup", hashlib.sha256(data).hexdigest(), bool(ss.get("markup_sheet"))), "markup", data


def _analyse(kind: str, payload) -> None:
    """Runs one analysis; sets ss.analysis, ss.artwork and the caption of the analysed request."""
    notes: list[str] = []
    if kind == "text":
        pdf = sample("artwork.pdf")
        analysis = state.analyze(pdf, _sample_spec(), payload, settings, st.write)
        caption = "Analysed email"
    elif kind == "eml":
        message, files = eml.read_eml(payload)
        if not message.body.strip():
            raise ValueError("the email has no text")
        saved = eml.save_attachments(message, files, settings.out_dir / "uploads")
        pdf = saved.get("artwork") or sample("artwork.pdf")
        spec = saved.get("content_sheet") or (_sample_spec() if "artwork" not in saved else None)
        if "artwork" not in saved:
            notes.append("No single artwork PDF attached: the sample artwork is used.")
        if "artwork" in saved and "content_sheet" not in saved:
            notes.append("No content sheet attached: the artwork is not compared with a sheet.")
        analysis = state.analyze(pdf, spec, message.body, settings, st.write)
        caption = f"Analysed email · {message.header_line()}"
        if message.attachments:
            caption += " · attached: " + ", ".join(a.name for a in message.attachments)
    else:
        spec = _sample_spec() if ss.get("markup_sheet") else None
        analysis, pdf, read = state.analyze_markup(payload, spec, settings, st.write)
        caption = (f"Comments read from the marked-up PDF: {len(read.comments)}, "
                   f"{read.by_rule} by rules, {read.by_model} by the model")  # fmt: skip
        notes += [f"Not understood: {line}" for line in read.email.not_understood]
    ss.png = render.page_png(analysis.result.ctx.art_doc[0])
    ss.analysis, ss.answers, ss.decisions = analysis, {}, {}
    ss.artwork, ss.request_caption, ss.request_notes = pdf, caption, notes


def run_analysis(request) -> None:
    reset()
    identity, kind, payload = request
    error, miss = None, False
    with st.status("Analysing…", expanded=True) as status:
        try:
            _analyse(kind, payload)
            status.update(label="Analysis complete", state="complete", expanded=False)
        except LLMUnavailable as exc:  # client messages carry no request details
            if "OFFLINE" in str(exc):
                miss = True
                error = ("This request is not in the offline cache. Use a sample, or run with the model "
                         "enabled (`make dev`).")  # fmt: skip
            else:
                error = f"The request could not be read by the model: {exc}"
        except ValueError as exc:
            error = f"This file could not be used: {exc}"
        except Exception as exc:  # noqa: BLE001 - show the type only, never internals
            error = f"The analysis failed ({type(exc).__name__}). Check the terminal."
            print(f"analysis failed: {type(exc).__name__}: {exc}")
        if error:
            status.update(label="Analysis stopped", state="error")
    ss.error, ss.cache_miss, ss.failed_request = error, miss, identity
    ss.analysed = identity if not error else None


def restore_sample() -> None:
    ss.email_text = sample("email.txt").read_text(encoding="utf-8")
    ss.source = SOURCES[0]
    reset()


# ----------------------------------------------------------------------------------------------- questions


def set_answer(qid: str, widget: str) -> None:
    value = ss.get(widget)
    if value is not None and str(value).strip():
        put_answer(qid, str(value).strip())


def put_answer(qid: str, value: str | None) -> None:
    state.answer_question(ss.analysis, ss.answers, qid, value, settings, ss.decisions)
    ss.final = False


def question_input(q, widget: str, preset: str | None) -> None:
    options = [o for o in q.options if o != DESIGNER]
    if options:
        index = options.index(preset) if preset in options else None
        st.selectbox(q.id, options, index=index, key=widget, label_visibility="collapsed",
                     placeholder="Choose…", on_change=None if preset else set_answer,
                     args=None if preset else (q.id, widget))  # fmt: skip
    else:
        st.text_input(q.id, value=preset or "", key=widget, label_visibility="collapsed",
                      placeholder="Type a number" if q.numeric else "Type your answer",
                      on_change=None if preset else set_answer,
                      args=None if preset else (q.id, widget))  # fmt: skip


def question_card(q) -> None:
    widget = f"q-{q.id}"
    with st.container(border=True):
        st.markdown(f"**{html.escape(q.text)}**", unsafe_allow_html=True)
        st.caption(q.why)
        if q.problem:
            st.error(f"Answer not accepted: {q.problem}")
        entry, first, second = st.columns([5, 2, 3], vertical_alignment="center")
        with entry:
            question_input(q, widget, q.default)
        if q.default:
            first.button("Confirm", key=f"ok-{q.id}", type="primary", on_click=set_answer,
                         args=(q.id, widget), width="stretch")  # fmt: skip
        second.button("Leave for designer", key=f"d-{q.id}", on_click=put_answer,
                      args=(q.id, DESIGNER), width="stretch")  # fmt: skip


def questions_panel(brief) -> None:
    order = {"must_answer": 0, "confirm_default": 1}
    waiting = sorted((q for q in brief.questions if not q.answer), key=lambda q: order[q.group])
    done = [q for q in brief.questions if q.answer]
    st.subheader(f"Questions for you ({len(waiting)})")
    if not waiting:
        st.success("All questions are answered.")
    else:
        with st.container(height=430, border=False):
            group = None
            for q in waiting:
                if q.group != group:
                    group = q.group
                    st.markdown("**Must answer**" if group == "must_answer" else "**Confirm the default**")
                question_card(q)
    if done:
        with st.expander(f"Answered ({len(done)})"):
            for q in done:
                text, button = st.columns([5, 1], vertical_alignment="center")
                text.text(f"{q.text}\n→ {q.answer}")
                button.button("Clear", key=f"c-{q.id}", on_click=put_answer, args=(q.id, None))


# --------------------------------------------------------------------------------------------------- brief


def act(action, row, widget: str | None = None) -> None:
    ss.final = False
    if action == "accept":
        ss.notice = state.accept(row, ss[widget], ss.decisions)
    elif action == "reject":
        state.reject(row, ss.decisions)
    elif action == "defer":
        state.defer(row, ss.decisions)
    else:
        ss.decisions.pop(row.key, None)


def accept_all(rows) -> None:
    state.accept_certain(rows, ss.decisions)


def brief_table(rows) -> None:
    table = [
        {
            "#": r.n,
            "Confidence": CONFIDENCE[r.confidence],
            "Element": r.element,
            "Current → New": f"{r.current} → {r.new}",
            "Decision": DECISION.get(state.decision_label(r), state.decision_label(r)),
        }
        for r in rows
    ]
    # a new key when the set of rows changes, so an old selection cannot point at another row
    event = st.dataframe(
        table,
        key=f"table-{hash(tuple(r.key for r in rows))}",
        on_select="rerun",
        selection_mode="single-row",
        hide_index=True,
        width="stretch",
        height=390,
        column_config={
            "#": st.column_config.NumberColumn(width=35),
            "Confidence": st.column_config.TextColumn(width=125),
            "Element": st.column_config.TextColumn(width=135),
            "Current → New": st.column_config.TextColumn(width=170),
            "Decision": st.column_config.TextColumn(width=125),
        },
    )
    picked = event.selection.rows
    if picked and picked[0] < len(rows):
        ss.selected = rows[picked[0]].key


def details(row, shown) -> None:
    """`row` is the rebuilt row, `shown` the same row with the user's decision applied."""
    with st.container(border=True):
        st.markdown(f"**Row {row.n} · {html.escape(row.element)}** · {CONFIDENCE[row.confidence]}",
                    unsafe_allow_html=True)  # fmt: skip
        st.text(f"Current:  {row.current}\nLocation: {row.location}")
        st.caption("Reason")
        st.text(shown.reason)
        st.caption("Source")
        st.text(shown.source.replace("; ", "\n"))
        widget = f"v-{row.key}-{hash((row.new, shown.new))}"
        st.text_input("New value", value=shown.new, key=widget,
                      help="Change the value and press Accept to save it.")  # fmt: skip
        a, b, c, d = st.columns([2, 2, 3, 2])
        a.button("Accept", on_click=act, args=("accept", row, widget), type="primary", width="stretch")
        b.button("Reject", on_click=act, args=("reject", row), width="stretch")
        c.button("Leave for designer", on_click=act, args=("defer", row), width="stretch")
        d.button("Reset", on_click=act, args=("reset", row), width="stretch")
        if ss.get("notice"):
            st.warning(ss.pop("notice"))


def results(analysis) -> None:
    brief = state.rebuild(analysis, ss.answers, settings)
    changed, removed = state.drop_outdated(brief.rows, ss.decisions)
    if changed or removed:
        ss.changed = ss.get("changed", set()) | set(changed)
        ss.removed = removed
        ss.final = False
    rows = state.apply_decisions(brief.rows, ss.decisions)

    with st.container(border=True):
        st.caption(ss.get("request_caption", "Analysed email"))
        st.text(analysis.email_text)
    for note in ss.get("request_notes", []):
        st.warning(note)

    must = [q for q in brief.questions if q.group == "must_answer"]
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Brief rows", len(rows), border=True)
    m2.metric("Must-answer open", f"{sum(not q.answer for q in must)} of {len(must)}", border=True)
    m3.metric("Pre-existing issues", len(brief.findings), border=True,
              help=state.severity_counts(brief))  # fmt: skip
    m4.metric("Untraceable numbers", len(analysis.untraceable), border=True,
              help="Numbers offered by the tool that are neither in an input nor computed in code.")  # fmt: skip
    st.caption(f"Pre-existing issues by severity: {state.severity_counts(brief) or 'none'}")
    if analysis.untraceable:
        st.error("Untraceable numbers: " + ", ".join(analysis.untraceable))

    progress_guide(brief, rows)
    # only the open view is drawn: a click in the brief never waits for the preview or the verify check
    view = st.segmented_control("View", VIEWS, key="view", default=VIEWS[0], label_visibility="collapsed")
    if view == VIEWS[1]:
        after_view(analysis, rows)
    elif view == VIEWS[2]:
        verify_view(analysis, brief, rows)
    else:
        brief_view(analysis, brief, rows)


def progress_guide(brief, rows) -> None:
    """Where the reviewer is: questions, then row decisions, then finalise."""
    open_q = sum(not q.answer for q in brief.questions)
    open_rows = sum(state.unresolved(r) for r in rows)
    done = (len(brief.questions) - open_q) + (len(rows) - open_rows)
    total = len(brief.questions) + len(rows)
    if open_q:
        step = f"Step 1 of 3: answer the questions ({open_q} left)"
    elif open_rows:
        step = (
            f"Step 2 of 3: decide every row ({open_rows} left; 'Accept all CERTAIN rows' does most of them)"
        )
    else:
        step = "Step 3 of 3: finalise, check the before/after view, download"
    st.progress(done / total if total else 1.0, text=step)


def brief_view(analysis, brief, rows) -> None:
    left, right = st.columns([1, 1], gap="medium")
    keys = {r.key: r for r in brief.rows}
    with right:
        questions_panel(brief)
        st.subheader("Revision brief")
        reset_warnings(rows)
        if not rows:
            st.info("No changes were found in this email.")
        else:
            st.button("Accept all CERTAIN rows", on_click=accept_all, args=(brief.rows,))
            brief_table(rows)
            if ss.get("selected") in keys:
                details(keys[ss.selected], next(r for r in rows if r.key == ss.selected))
            else:
                st.caption("Select a row (box at its left edge) to see its reason and source and to decide.")
            finalize(rows)
        downloads(analysis, brief, rows)

    selected = next((r.n for r in rows if r.key == ss.get("selected")), None)
    with left, st.container(key="carton"):
        marks = render.boxes(rows, analysis.result.elements.elements, analysis.result.ctx.art_doc[0])
        st.image(render.annotate(ss.png, marks, selected), width="stretch")
        st.caption("🟢 Certain  ·  🔵 AI suggested  ·  🟠 Needs answer  ·  dashed = hidden on the artwork")
        boxed = {m[0] for m in marks}
        off = [f"{r.n}. {r.element}" for r in rows if r.n not in boxed and r.status != "REJECTED"]
        if off:
            st.caption("Not on the artwork: " + "  ·  ".join(off))

    extras(analysis, brief)


def reset_warnings(rows) -> None:
    """Shown until the row has a decision again."""
    for r in rows:
        if r.key in ss.get("changed", set()) and r.status == "PENDING":
            st.warning(f"Row {r.n} changed after your answer; review it again.")
    for element in ss.get("removed", []):
        st.warning(f"The row '{element}' was removed after your answer; your decision on it was dropped.")


def finalize(rows) -> None:
    open_rows = [r.n for r in rows if state.unresolved(r)]
    if open_rows:
        verb = "needs" if len(open_rows) == 1 else "need"
        numbers = ", ".join(map(str, open_rows))
        st.caption(f"{state.plural(len(open_rows), 'row')} still {verb} a decision: {numbers}")
        ss.final = False
    if st.button("Finalize brief", disabled=bool(open_rows), type="primary"):
        ss.final = True
    if ss.get("final"):
        st.success("Brief finalised.")


def downloads(analysis, brief, rows) -> None:
    finalised = bool(ss.get("final"))
    draft = is_draft(rows, finalised)
    sig = (_signature(rows), finalised)
    ready = ss.get("exports")
    if not ready or ready[0] != sig:
        # built on request only: building them on every click made each answer slow
        if st.button(
            "Prepare the downloads (annotated PDF with the before/after page, and XLSX)", width="stretch"
        ):
            ss.exports = (sig, *_build_exports(analysis, brief, rows, finalised))
            ready = ss.exports
        else:
            return
    _, pdf, xlsx = ready
    if pdf is None:
        ss.pop("exports", None)
        return
    first, second = st.columns(2)
    suffix = " (DRAFT)" if draft else ""
    first.download_button(f"Download annotated PDF{suffix}", pdf, file_name(PDF_NAME, "pdf", draft),
                          "application/pdf", on_click="ignore", width="stretch")  # fmt: skip
    second.download_button(f"Download XLSX{suffix}", xlsx, file_name(XLSX_NAME, "xlsx", draft),
                           "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                           on_click="ignore", width="stretch")  # fmt: skip


def _build_exports(analysis, brief, rows, finalised: bool):
    try:
        _, jpg, info = mock(analysis, rows)
        pdf = annotated_pdf(ss.artwork, rows, brief.questions, analysis.result.elements.elements,
                            finalised=finalised, after=(jpg, info.lines()))  # fmt: skip
        xlsx = xlsx_bytes(brief, rows, finalised=finalised,
                          describe=lambda e: state.evidence_text(analysis, e))  # fmt: skip
    except Exception as exc:  # noqa: BLE001 - the brief stays usable without the exports
        st.error(f"The exports could not be built ({type(exc).__name__}). Check the terminal.")
        print(f"export failed: {type(exc).__name__}: {exc}")
        return None, None
    return pdf, xlsx


def _signature(rows) -> tuple:
    """What the mock-up and the verify check depend on: values and decisions, not acceptance alone."""
    return tuple((r.n, r.new, r.status, r.deferred, r.confidence) for r in rows)


def mock(analysis, rows):
    """(png for the page, jpeg for the PDF export, Mockup info), drawn once per brief state."""
    sig = (str(ss.artwork), tuple((r.n, r.new, r.status == "REJECTED", r.deferred, r.confidence,
                                   r.status == "EDITED") for r in rows))  # fmt: skip
    cache = ss.setdefault("mock", {})
    if sig not in cache:
        doc, info = mockup.render(analysis.result, rows, ss.artwork)
        page = doc[0]
        png = page.get_pixmap(matrix=pymupdf.Matrix(1.4, 1.4), alpha=False).tobytes("png")
        jpg = page.get_pixmap(dpi=150, alpha=False).tobytes("jpeg", jpg_quality=85)
        doc.close()
        cache.clear()
        cache[sig] = (png, jpg, info)
    return cache[sig]


def after_view(analysis, rows) -> None:
    st.caption("The brief applied to the artwork as a mock-up: the new text in the pack's own font where the PDF "
               "allows, open values as hatched placeholders, model suggestions outlined. Not print-ready.")  # fmt: skip
    try:
        png, _, info = mock(analysis, rows)
        if "before_png" not in ss:
            ss.before_png = mockup.before_png(analysis.result, ss.artwork, zoom=1.4)
    except Exception as exc:  # noqa: BLE001 - the brief stays usable without the preview
        st.error(f"The preview could not be drawn ({type(exc).__name__}). Check the terminal.")
        print(f"preview failed: {type(exc).__name__}: {exc}")
        return
    for line in info.warnings():
        st.warning(line)
    before, after = st.columns(2, gap="small")
    before.markdown("**Before**")
    before.image(ss.before_png, width="stretch")
    after.markdown("**After (mock-up)**")
    after.image(png, width="stretch")
    st.markdown("**Copy-fit and what was drawn**")
    st.text("\n".join(info.lines()) or "Nothing to draw yet.")


def verify_view(analysis, brief, rows) -> None:
    st.caption("When the designer sends version 2 of the artwork, check it against this brief as it stands: "
               "every new value where the old one was, old values gone, do-not-change elements untouched, "
               "and no other text changed. No model is used.")  # fmt: skip
    upload = st.file_uploader("Version 2 of the artwork (PDF)", type=["pdf"], key="v2_file")
    first, second = st.columns(2)
    check = first.button("Check version 2", type="primary", disabled=upload is None, width="stretch")
    demo = second.button("Make a demo version 2 with planted mistakes and check it", width="stretch")
    if check or demo:
        with st.spinner("Checking version 2…"):
            try:
                if demo:
                    v2, planted = demo_v2(analysis.result, rows, ss.artwork)
                else:
                    v2, planted = upload.getvalue(), []
                report = verify(ss.artwork, v2, rows, brief.do_not_change, analysis.result.elements.elements,
                                analysis.result.model.panels)  # fmt: skip
                ss.verify = {"report": report, "pdf": verify_pdf(v2, report), "planted": planted,
                             "sig": _signature(rows)}  # fmt: skip
            except Exception as exc:  # noqa: BLE001
                st.error(
                    f"Version 2 could not be checked ({type(exc).__name__}). Is it a PDF of this artwork?"
                )
                print(f"verify failed: {type(exc).__name__}: {exc}")
    result = ss.get("verify")
    if not result:
        return
    report = result["report"]
    if result["sig"] != _signature(rows):
        st.info("The brief changed since this check. Run it again to check against the current brief.")
    (st.error if report.counts()["FAIL"] else st.success)(report.headline())
    if not report.same_page_size:
        st.warning("The two versions have different page sizes: positions were compared as they are.")
    for k, c in enumerate([c for c in report.checks if c.status in ("FAIL", "WARN")], 1):
        with st.expander(f"{STATUS[c.status]} · {c.what} · {c.element[:70]}", expanded=k <= 3):
            st.markdown(f"**Expected:** {html.escape(c.expected)}")
            st.markdown(f"**Found:** {html.escape(c.found)}")
            if c.detail:
                st.caption(c.detail)
    if result["planted"]:
        st.caption("Planted in the demo version 2: " + "; ".join(result["planted"]))
        kinds = {e.id: e.kind for e in analysis.result.elements.elements}
        open_net = [c for c in report.checks if c.status == "NOT_CHECKED" and c.row is not None
                    and any(kinds.get(i) == "net_qty" for r in rows if r.n == c.row for i in r.element_ids)]  # fmt: skip
        if open_net:
            st.caption("The net weight is still open in this brief, so its planted mistake is not checked: "
                       "confirm the net quantity question, then run the check again.")  # fmt: skip
    st.dataframe(
        [{"Result": STATUS[c.status], "Check": c.what, "Element": c.element, "Expected": c.expected,
          "Found": c.found, "Note": c.detail} for c in report.checks],  # fmt: skip
        hide_index=True, width="stretch", height=420,
    )  # fmt: skip
    st.download_button("Download the check as a PDF (version 2 with boxes, then the results)", result["pdf"],
                       "verify_version2.pdf", "application/pdf", on_click="ignore")  # fmt: skip


def extras(analysis, brief) -> None:
    with st.expander(f"Pre-existing issues on current artwork ({len(brief.findings)})"):
        st.caption("Found on the artwork as it is today. Outside the scope of the email.")
        for f in brief.findings:
            rule = f"{f.rule_ref} ({'verified' if f.verified else 'unverified'})" if f.rule_ref else ""
            evidence = "\n".join(f"  • {state.evidence_text(analysis, e)}" for e in f.evidence)
            st.markdown(f"**{f.severity}** · {html.escape(f.title)}", unsafe_allow_html=True)
            st.text("\n".join(filter(None, [f.explanation, f"Rule: {rule}" if rule else "", evidence])))
    with st.expander(f"Do not change ({len(brief.do_not_change)})"):
        st.dataframe(
            [
                {"Element": k.element, "Text": k.text or "(graphic)", "Location": k.location, "Note": k.note}
                for k in brief.do_not_change
            ],
            hide_index=True,
            width="stretch",
        )
    if brief.notes:
        with st.expander(f"Notes ({len(brief.notes)})"):
            st.text("\n".join(brief.notes))


def main() -> None:
    st.set_page_config(page_title="Revision brief", page_icon="📦", layout="wide")
    css = (Path(__file__).parent / "style.css").read_text(encoding="utf-8")
    st.html(f"<style>{css}</style>")
    st.title("Artwork change request → revision brief")
    if settings.offline:
        st.caption("Offline mode: model answers come from the local cache.")

    missing = [n for n in ("artwork.pdf", "email.txt") if not sample(n).exists()]
    if missing:
        st.error(f"Sample files missing from the data folder: {', '.join(missing)}")
        return
    if "email_text" not in ss:
        ss.email_text = sample("email.txt").read_text(encoding="utf-8")
    ss.setdefault("markup_sheet", True)
    # decide what is stale before drawing, so the input opens or collapses accordingly
    analysis = ss.get("analysis")
    request = current_request()
    identity = request[0] if request else None
    changed_email = bool(analysis) and ss.get("analysed") != identity
    if changed_email or (ss.get("error") and ss.get("failed_request") != identity):
        reset()
        analysis = None
    label = "Change request (edit and analyse again)" if analysis else "Change request"
    with st.expander(label, expanded=analysis is None):
        source = st.radio("Request", SOURCES, key="source", horizontal=True, label_visibility="collapsed")
        if source == SOURCES[0]:
            st.text_area("Change-request email", key="email_text", height=130, label_visibility="collapsed")
        elif source == SOURCES[1]:
            st.file_uploader("Saved email (.eml)", type=["eml"], key="eml_file",
                             help="Gmail: open the message, ⋮ menu, Download message. Outlook: File, Save As. "
                                  "An attached artwork PDF and content sheet are used too.")  # fmt: skip
            st.download_button("Download a sample .eml (the sample email, artwork and sheet attached)",
                               sample_eml(), "change_request_sample.eml", "message/rfc822", on_click="ignore")  # fmt: skip
        else:
            st.file_uploader("Marked-up artwork (PDF with comments)", type=["pdf"], key="markup_file",
                             help="Strike-outs, highlights and notes on the artwork, from Acrobat, Edge, "
                                  "Preview and similar viewers.")  # fmt: skip
            st.toggle(
                "Use the demo marked-up PDF (the sample email's changes as comments)", key="markup_demo"
            )
            st.checkbox("Also compare with the sample content sheet", key="markup_sheet")
            if ss.get("markup_demo"):
                st.download_button("Download the demo marked-up PDF to look at its comments", sample_markup(),
                                   "demo_marked_up.pdf", "application/pdf", on_click="ignore")  # fmt: skip
        request = current_request()
        clicked = st.button("Analyze", type="primary", disabled=request is None)
    if clicked and request:
        run_analysis(request)
        if ss.get("analysis"):
            st.rerun()  # redraw with the input collapsed

    if ss.get("error"):
        st.error(ss.error)
        if ss.cache_miss:
            st.button("Restore sample email", on_click=restore_sample)
    elif analysis:
        results(analysis)
    elif changed_email:
        st.info("The request changed. Press Analyze again.")
    else:
        st.info("The sample artwork, content sheet and email are loaded. Press **Analyze**, or choose a saved "
                "email or a marked-up PDF above.")  # fmt: skip


if (
    __name__ == "__main__"
):  # `streamlit run` runs this file as __main__; streamlit_app.py runs it the same way
    main()
