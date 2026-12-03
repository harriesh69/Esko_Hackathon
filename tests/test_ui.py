"""UI logic on the synthetic pack: decisions, finalising, boxes; and the empty page. No network."""

from streamlit.testing.v1 import AppTest
from test_brief import brief

from esko_brief.config import REPO_ROOT
from esko_brief.ui import render, state


def by_confidence(rows, confidence):
    return next(r for r in rows if r.confidence == confidence and not r.deferred)


def test_open_row_cannot_be_accepted_but_can_be_edited_or_deferred():
    rows, decisions = brief().rows, {}
    row = by_confidence(rows, "NEEDS_ANSWER")
    assert state.accept(row, row.new, decisions) and not decisions
    assert state.accept(row, "my value", decisions) is None
    edited = next(r for r in state.apply_decisions(rows, decisions) if r.key == row.key)
    assert (edited.status, edited.new) == ("EDITED", "my value")
    assert edited.source.endswith("edited by user") and not state.unresolved(edited)
    state.defer(row, decisions)
    deferred = next(r for r in state.apply_decisions(rows, decisions) if r.key == row.key)
    assert deferred.deferred and not state.unresolved(deferred)
    assert state.decision_label(deferred) == "Left for designer"


def test_accept_all_touches_certain_rows_only_and_keeps_decisions():
    rows, decisions = brief().rows, {}
    certain = by_confidence(rows, "CERTAIN")
    state.reject(certain, decisions)
    state.accept_certain(rows, decisions)
    after = state.apply_decisions(rows, decisions)
    assert next(r for r in after if r.key == certain.key).status == "REJECTED"
    assert all(r.status == "PENDING" for r in after if r.confidence != "CERTAIN")
    assert any(state.unresolved(r) for r in after)


def test_answers_are_not_decisions():
    answered = brief({"c1.net_format": "designer"}).rows
    assert all(state.unresolved(r) for r in answered)
    assert state.plural(1, "row") == "1 row" and state.plural(2, "row") == "2 rows"


def test_leave_for_designer_on_a_question_marks_its_rows():
    base = brief()
    analysis = state.Analysis(None, None, "", base, [])
    answers, decisions = {}, {}
    # rebuild() needs a real pack; on the synthetic one, build the brief directly
    original, state.rebuild = state.rebuild, lambda a, ans, s: brief(ans) if ans else base
    try:
        state.answer_question(analysis, answers, "c1.net_format", "designer", None, decisions)
        linked = state.linked_rows(brief(answers), "c1.net_format")
        after = state.apply_decisions(brief(answers).rows, decisions)
        assert linked and set(decisions) == {r.key for r in linked}
        assert {state.decision_label(r) for r in after if r.key in decisions} == {"Left for designer"}
        assert all(r.status == "PENDING" for r in after if r.key not in decisions)
        state.answer_question(analysis, answers, "c1.net_format", None, None, decisions)
        assert not answers and not decisions
        state.answer_question(analysis, answers, "c1.net_format", "NET WT 11 OZ (300 g)", None, decisions)
        assert not decisions
    finally:
        state.rebuild = original


def test_outdated_decisions_are_dropped_and_reported():
    rows, decisions = brief().rows, {}
    state.reject(rows[0], decisions)
    state.reject(rows[1], decisions)
    rebuilt = [rows[0].model_copy(update={"new": "something else"})]
    assert state.drop_outdated(rebuilt, decisions) == ([rows[0].key], [rows[1].element])
    assert not decisions


def test_decision_is_dropped_when_the_proposed_value_changes():
    rows, decisions = brief().rows, {}
    row = by_confidence(rows, "CERTAIN")
    state.reject(row, decisions)
    changed = [row.model_copy(update={"new": "something else"})]
    assert state.apply_decisions(changed, decisions)[0].status == "PENDING"


def test_boxes_carry_row_numbers_and_skip_rejected_rows():
    from test_brief import pack

    elements = pack().elements.elements
    rows, decisions = brief().rows, {}
    marks = render.boxes(rows, elements)
    assert {m[0] for m in marks} == {r.n for r in rows if r.element_ids}
    boxed = next(r for r in rows if r.element_ids)
    state.reject(boxed, decisions)
    assert boxed.n not in {m[0] for m in render.boxes(state.apply_decisions(rows, decisions), elements)}


def test_page_starts_empty_without_errors(tmp_path, monkeypatch):
    from esko_brief import config

    (tmp_path / "artwork.pdf").write_bytes(b"%PDF-1.4")
    (tmp_path / "email.txt").write_text("Please change the line.", encoding="utf-8")
    fake = config.Settings(offline=True, data_dir=tmp_path, cache_dir=tmp_path / "llm")
    monkeypatch.setattr(config, "get_settings", lambda: fake)
    at = AppTest.from_file(str(REPO_ROOT / "esko_brief" / "ui" / "app.py"), default_timeout=30).run()
    assert not at.exception
    assert "Press **Analyze**" in at.info[0].value
    assert not at.button[0].disabled
