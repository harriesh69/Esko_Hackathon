"""The evaluation matcher and number check, on made-up rows."""

import importlib.util
from types import SimpleNamespace

from esko_brief.config import REPO_ROOT

spec = importlib.util.spec_from_file_location("run_eval", REPO_ROOT / "eval" / "run_eval.py")
ev = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ev)


def row(element="Net quantity statement", current="200g", new="TBD", confidence="NEEDS_ANSWER", qids=("q",)):
    return SimpleNamespace(
        key="c1.x", element=element, current=current, new=new, confidence=confidence,
        question_ids=list(qids), reason="",
    )  # fmt: skip


QUESTIONS = {"q": SimpleNamespace(default="NET WT 10 OZ (283 g)", group="confirm_default")}


def test_row_matching():
    want = {"element": "Net quantity", "current": "200", "proposal": ["10"], "proposal_grams_of_oz": 10}
    assert ev.row_matches(want, row(), QUESTIONS)
    assert not ev.row_matches({**want, "proposal_grams_of_oz": 11}, row(), QUESTIONS)
    assert not ev.row_matches({"element": "Barcode"}, row(), QUESTIONS)
    assert not ev.row_matches({"confidence_not": "NEEDS_ANSWER"}, row(), QUESTIONS)
    assert not ev.row_matches({"group": "must_answer"}, row(), QUESTIONS)
    assert ev.forbidden_match({"element": ""}, row())
    assert not ev.forbidden_match({"current": "storage"}, row())


def test_untraceable_numbers():
    result = SimpleNamespace(
        elements=SimpleNamespace(elements=[SimpleNamespace(text="200g")], of_kind=lambda *k: []),
        spec=None,
        model=SimpleNamespace(barcode=SimpleNamespace(upc_a=None)),
    )
    brief = SimpleNamespace(
        rows=[row(new="NET WT 10.58 OZ (300 g)"), row(new="999 g"), row(new="GS1 code")],
        questions=[SimpleNamespace(default="200")],
    )
    assert ev.untraceable_numbers(brief, result, "now 300 g") == ["999"]


def test_forbidden_current_must_start_the_value():
    rule = {"current": "Vegetable Oil"}
    assert ev.forbidden_match(rule, row(current="Vegetable Oil (A and B)"))
    assert not ev.forbidden_match(rule, row(current="INGREDIENTS: Oats, Vegetable Oil"))
