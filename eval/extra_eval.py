"""The rest of the full evaluation: unseen holdout 3, marked-up PDFs, and verify mode.

- holdout 3 (h5-h12): written before any run. Scoring needs the model once; the first complete run is frozen in
  eval/holdout3_first_run.json and never overwritten, so the reported number cannot be tuned afterwards.
- markup: comments added to the sample artwork, scored like emails. Read by rules, no model.
- verify: a version 2 with planted mistakes (all must be caught) and a correct version 2 (no false alarms).
"""

from __future__ import annotations

import json
from datetime import date

import pymupdf
import yaml

from esko_brief.config import REPO_ROOT
from esko_brief.llm.client import LLMClient, LLMUnavailable
from esko_brief.pipeline.brief_builder import brief_from_text, build_brief
from esko_brief.pipeline.classify import ClassifyResult
from esko_brief.pipeline.markup import add_comments, read_markup
from esko_brief.preview.plan import plan
from esko_brief.preview.render import render_after
from esko_brief.verify.checks import verify
from esko_brief.verify.demo import demo_v2

FIXTURES = REPO_ROOT / "tests" / "fixtures"
ARTWORK = REPO_ROOT / "data" / "artwork.pdf"
FROZEN = REPO_ROOT / "eval" / "holdout3_first_run.json"


# ------------------------------------------------------------------------------------------- holdout 3


def holdout3(result: ClassifyResult, client: LLMClient, score) -> tuple[list[dict], list[str]]:
    """(scores of the emails that could run, names that need the model)."""
    folder = FIXTURES / "holdout3"
    scores, waiting = [], []
    for path in sorted((folder / "expected").glob("*.yaml"), key=lambda p: int(p.stem[1:])):
        expected = yaml.safe_load(path.read_text(encoding="utf-8"))
        email = (folder / "emails" / f"{path.stem}.txt").read_text(encoding="utf-8")
        try:
            brief = brief_from_text(result, email, client)
        except LLMUnavailable:
            waiting.append(path.stem)
            continue
        s = score(path.stem, expected, brief, result, email)
        s["brief_rows"] = [
            f"{r.confidence[:5]} {r.element}: {r.current[:40]} -> {r.new[:60]}" for r in brief.rows
        ]
        scores.append(s)
    if scores and not waiting and not FROZEN.exists():
        FROZEN.write_text(
            json.dumps({"date": date.today().isoformat(), "scores": scores}, indent=1), encoding="utf-8"
        )
    return scores, waiting


def holdout3_section(scores, waiting, headline, table) -> list[str]:
    out = ["", "## unseen holdout 3 (h5-h12): written before any run"]
    if FROZEN.exists():
        frozen = json.loads(FROZEN.read_text(encoding="utf-8"))
        out += [f"Frozen first complete run ({frozen['date']}), before any fix:", headline(frozen["scores"]), "",
                *table(frozen["scores"])]  # fmt: skip
    elif waiting:
        out += [f"Not scored yet: {len(waiting)} of 8 emails need the model ({', '.join(waiting)}). "
                "Run `make eval-live` once with a Gemini key; the first complete run is frozen."]  # fmt: skip
    if scores and not waiting:
        out += ["", f"Current run (after any later fixes): {headline(scores)}"]
    return out


# ---------------------------------------------------------------------------------------------- markup


def markup(result: ClassifyResult, client: LLMClient, score) -> list[dict]:
    cases = yaml.safe_load((FIXTURES / "markup" / "cases.yaml").read_text(encoding="utf-8"))
    out = []
    for name, case in cases.items():
        if "comments_from" in case:
            spec = yaml.safe_load((REPO_ROOT / case["comments_from"]).read_text(encoding="utf-8"))
            comments = spec["comments"]
        else:
            comments = case["comments"]
        read = read_markup(add_comments(ARTWORK, comments), result.elements.elements, client)
        brief = build_brief(result, read.email, client)
        s = score(name, {**case, "change_kinds": []}, brief, result, read.text)
        s["comments"] = len(read.comments)
        s["by_rule"] = read.by_rule
        s["not_understood"] = len(read.email.not_understood)
        s["not_understood_expected"] = case.get("not_understood", 0)
        out.append(s)
    return out


def markup_section(scores, headline, table) -> list[str]:
    comments = sum(s["comments"] for s in scores)
    ruled = sum(s["by_rule"] for s in scores)
    wrong_nu = [s["email"] for s in scores if s["not_understood"] != s["not_understood_expected"]]
    return ["", "## marked-up PDFs (comments instead of an email; read by rules, no model)",
            f"{headline(scores).replace('emails', 'marked-up PDFs')} | comments read by rules {ruled}/{comments}"
            + (f" | unexpected 'not understood' count: {', '.join(wrong_nu)}" if wrong_nu else ""),
            "", *table(scores)]  # fmt: skip


# ---------------------------------------------------------------------------------------------- verify


def verify_eval(result: ClassifyResult, client: LLMClient) -> dict:
    email = (REPO_ROOT / "data" / "email.txt").read_text(encoding="utf-8")
    answers = yaml.safe_load((REPO_ROOT / "data" / "demo" / "answers.yaml").read_text(encoding="utf-8"))
    brief = brief_from_text(result, email, client, answers)
    rows, keep, els, panels = brief.rows, brief.do_not_change, result.elements.elements, result.model.panels
    kinds = {r.n: {e.kind for e in els if e.id in r.element_ids} for r in rows}

    def expected_fail(c) -> str | None:
        if c.what == "do not change":
            return "typo"
        if c.row is not None and "net_qty" in kinds.get(c.row, set()):
            return "net weight"
        if c.row is not None and "barcode" in kinds.get(c.row, set()):
            return "barcode"
        return None

    v2, planted = demo_v2(result, rows, ARTWORK)
    report = verify(ARTWORK, v2, rows, keep, els, panels)
    fails = [c for c in report.checks if c.status == "FAIL"]
    caught = {expected_fail(c) for c in fails} - {None}
    false_planted = [c for c in fails if expected_fail(c) is None]

    edits, _ = plan(rows, els, result.ctx.art_doc[0], panels)
    doc, _ = render_after(ARTWORK, [e for e in edits if e.mode in ("replace", "remove")], None, (), title="")
    correct = verify(ARTWORK, doc.tobytes(), rows, keep, els, panels)
    doc.close()
    # the mock-up cannot erase barcode bars, so a correct version 2 still has the old code: that fail is right
    false_correct = [
        c for c in correct.checks if c.status in ("FAIL", "WARN") and expected_fail(c) != "barcode"
    ]
    with pymupdf.open(ARTWORK) as d:
        same = verify(d.tobytes(), d.tobytes(), rows, keep, els, panels)
    unchanged_flagged = [c for c in same.checks if c.status == "FAIL" and c.what.startswith("row")]
    return {
        "planted": len(planted), "caught": len(caught), "false_alarms_planted": [f"{c.what}: {c.element}" for c in false_planted],
        "false_alarms_correct": [f"{c.what}: {c.element}" for c in false_correct],
        "changed_rows": sum(1 for c in correct.checks if c.what.startswith("row") and c.status == "PASS"),
        "unchanged_v2_rows_failed": len(unchanged_flagged),
        "headline_planted": report.headline(), "headline_correct": correct.headline(),
    }  # fmt: skip


def verify_section(v: dict) -> list[str]:
    return [
        "", "## verify mode (version 2 against the approved brief; no model)",
        f"Planted mistakes caught: {v['caught']}/{v['planted']} | false alarms: {len(v['false_alarms_planted'])} "
        f"({v['headline_planted']})",
        f"Correct version 2: false alarms {len(v['false_alarms_correct'])}, rows confirmed {v['changed_rows']} "
        f"({v['headline_correct']}; the one barcode fail is right: the old bars are still there)",
        f"Unchanged artwork submitted as version 2: {v['unchanged_v2_rows_failed']} changed rows reported as not done",
        *[f"- false alarm: {x}" for x in v["false_alarms_planted"] + v["false_alarms_correct"]],
        "Synthetic version 2 files made from the sample: they show the checks work, not how real revisions vary.",
    ]  # fmt: skip


def run_all(result: ClassifyResult, client: LLMClient, score, headline, table) -> tuple[list[str], dict]:
    h3, waiting = holdout3(result, client, score)
    mk = markup(result, client, score)
    vf = verify_eval(result, client)
    lines = (
        holdout3_section(h3, waiting, headline, table)
        + markup_section(mk, headline, table)
        + verify_section(vf)
    )
    return lines, {"holdout3": h3, "holdout3_waiting": waiting, "markup": mk, "verify": vf}
