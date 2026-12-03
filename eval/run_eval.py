"""Mini evaluation of email -> brief against hand-written expectations (tests/fixtures/).

Usage: python eval/run_eval.py [--out data/out] [--emails-only]. OFFLINE=1 uses cached LLM answers only.
Sections: development emails, holdouts 1-3, marked-up PDFs and verify mode (eval/extra_eval.py).
One artwork: a smoke test, not accuracy evidence.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path

import yaml

from esko_brief.config import REPO_ROOT, get_settings
from esko_brief.llm.client import LLMClient
from esko_brief.pipeline import calculators as calc
from esko_brief.pipeline.brief_builder import Brief, brief_from_text
from esko_brief.pipeline.classify import ClassifyResult, classify
from esko_brief.pipeline.number_check import NUMBER, is_rounding_of, untraceable_numbers

FIXTURES = REPO_ROOT / "tests" / "fixtures"


def proposal(row, questions: dict) -> str:
    defaults = [questions[q].default for q in row.question_ids if q in questions]
    return " | ".join([row.new, *filter(None, defaults)])


def row_matches(want: dict, row, questions: dict) -> bool:
    low = lambda s: s.casefold()  # noqa: E731
    if not low(row.element).startswith(low(want.get("element", ""))):
        return False
    for key in ("current", "new"):
        if key in want and low(want[key]) not in low(getattr(row, key)):
            return False
    offered = proposal(row, questions)
    if any(low(part) not in low(offered) for part in want.get("proposal", [])):
        return False
    if "proposal_grams_of_oz" in want:
        grams = calc.oz_to_g(want["proposal_grams_of_oz"])
        if not any(is_rounding_of(n, grams) for n in NUMBER.findall(offered)):
            return False
    if "confidence" in want and row.confidence != want["confidence"]:
        return False
    if row.confidence == want.get("confidence_not"):
        return False
    group = want.get("group")
    return not group or any(questions[q].group == group for q in row.question_ids if q in questions)


def forbidden_match(rule: dict, row) -> bool:
    """`current` must be the row's current value or its start, not merely occur somewhere inside it."""
    return row.element.casefold().startswith(rule.get("element", "").casefold()) and (
        row.current.casefold().startswith(rule.get("current", "").casefold())
    )


def gold_label(want: dict) -> str:
    return f"{want['element']}" + (f" [{want['current']}]" if "current" in want else "")


def score(name: str, expected: dict, brief: Brief, result: ClassifyResult, email: str) -> dict:
    questions = {q.id: q for q in brief.questions}
    want_kinds = Counter(expected.get("change_kinds", []))
    got_kinds = Counter(c.kind for c in brief.email.changes)

    unused = list(brief.rows)
    found, missed = 0, []
    for want in expected["rows"]:
        hit = next(
            (r for r in unused if not r.key.startswith("ai.") and row_matches(want, r, questions)), None
        )
        if hit:
            unused.remove(hit)
            found += 1
        else:
            missed.append(want)
    label = lambda r: f"{r.element}: {r.new[:50]}"  # noqa: E731
    asked = [f"{q.id} {q.text}" for q in brief.questions]
    said = [f"{r.element} | {r.current} | {r.new} | {r.reason}" for r in brief.rows]
    said += [f"{q.id} {q.text}" for q in brief.questions] + brief.notes
    flags = {
        f"{key.replace('_', ' ')} '{pattern}'": any(re.search(pattern, t, re.I) for t in said)
        for key in ("should_flag", "nice_to_have")
        for pattern in expected.get(key, [])
    }
    return {
        "flags": flags,
        "email": name,
        "kinds_found": sum((want_kinds & got_kinds).values()),
        "kinds_expected": sum(want_kinds.values()),
        "extra_kinds": sorted((got_kinds - want_kinds).elements()) if want_kinds else [],
        "parsed_kinds": sorted(got_kinds.elements()),
        "rows_found": found,
        "rows_expected": len(expected["rows"]),
        "missed_rows": [gold_label(w) for w in missed],
        "unexpected_rows": [label(r) for r in unused if not r.key.startswith("ai.")],
        "ai_rows": [label(r) for r in brief.rows if r.key.startswith("ai.")],
        "forbidden_rows": [
            label(r) for r in brief.rows if any(forbidden_match(f, r) for f in expected["forbidden"])
        ],
        "missed_questions": [
            t for t in expected["must_ask"] if not any(re.search(t, a, re.I) for a in asked)
        ],
        "must_answer": sum(q.group == "must_answer" for q in brief.questions),
        "confirm_default": sum(q.group == "confirm_default" for q in brief.questions),
        "untraceable": untraceable_numbers(brief, result, email),
    }


def headline(scores: list[dict]) -> str:
    total = lambda k: sum(s[k] for s in scores)  # noqa: E731
    count = lambda k: sum(len(s[k]) for s in scores)  # noqa: E731
    return (
        f"{len(scores)} emails | change recall {total('kinds_found')}/{total('kinds_expected')} | "
        f"row recall {total('rows_found')}/{total('rows_expected')} | "
        f"untraceable numbers {count('untraceable')} | forbidden rows {count('forbidden_rows')}"
    )


def table(scores: list[dict]) -> list[str]:
    out = [
        "| email | changes | rows | unexpected | AI rows | forbidden | untraceable | must / confirm |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for s in scores:
        changes = f"{s['kinds_found']}/{s['kinds_expected']}" if s["kinds_expected"] else "n/a"
        out.append(
            f"| {s['email']} | {changes} | {s['rows_found']}/{s['rows_expected']} "
            f"| {len(s['unexpected_rows'])} | {len(s['ai_rows'])} | {len(s['forbidden_rows'])} "
            f"| {len(s['untraceable'])} | {s['must_answer']} / {s['confirm_default']} |"
        )
    for s in scores:
        for key in ("extra_kinds", "missed_rows", "unexpected_rows", "ai_rows", "forbidden_rows",
                    "missed_questions", "untraceable"):  # fmt: skip
            if s[key]:
                out.append(f"- {s['email']} {key.replace('_', ' ')}: {'; '.join(s[key])}")
        for name, ok in s.get("flags", {}).items():
            out.append(f"- {s['email']} {name}: {'yes' if ok else 'NO'}")
    return out


def run(folder: Path, result: ClassifyResult, client: LLMClient) -> list[dict]:
    scores = []
    for path in sorted((folder / "expected").glob("*.yaml")):
        expected = yaml.safe_load(path.read_text(encoding="utf-8"))
        email = (folder / "emails" / f"{path.stem}.txt").read_text(encoding="utf-8")
        brief = brief_from_text(result, email, client)
        scores.append(score(path.stem, expected, brief, result, email))
        scores[-1]["notes"] = brief.notes
        scores[-1]["brief_rows"] = [
            f"{r.confidence[:5]} {r.element}: {r.current[:40]} -> {r.new[:60]}" for r in brief.rows
        ]
        scores[-1]["rejected"] = [f"{r.email_quote} ({r.reason})" for r in brief.email.rejected]
    return scores


UNSEEN_NOTE = (
    "forbidden count corrected from 1 to 0: the scorer matched 'Vegetable Oil' inside the whole "
    "ingredient list; pipeline output unchanged."
)


AI_ONLY_NOTE = (
    "3 more gold rows appeared only as generic AI suggestions with no proposed value; one of them "
    "(the US nutrition panel) under a different element name."
)


def all_unseen(*runs: list[dict]) -> str:
    rows = [s for run in runs for s in run]
    found, expected = (sum(s[k] for s in rows) for k in ("rows_found", "rows_expected"))
    return f"All unseen emails, before fixes: {found}/{expected}."


def report(scores, first, holdout, original, unseen=()) -> str:
    out = [
        f"**{headline(scores)}**",
        "",
        "Smoke test on one artwork: few emails, expectations are drafts. Not accuracy evidence.",
        "",
        "## Development emails (the pipeline was fixed against these)",
        f"- first run, before fixes: {headline(first)}" if first else "- no first run recorded",
        f"- after fixes, expectations unchanged: {headline(scores)}",
        "",
        *table(scores),
        "",
        "## holdout (not tuned): original score",
        f"{headline(original)} (change kinds not specified for the holdout)",
        "",
        *table(original),
        "",
        "## the same two emails after fixes (no longer a holdout)",
        headline(holdout),
        "",
        *table(holdout),
    ]
    if unseen:
        out += [
            "",
            "## unseen holdout, before fixes (h3, h4; frozen first run)",
            headline(unseen),
            "",
            UNSEEN_NOTE,
            "",
            *table(unseen),
            "",
            AI_ONLY_NOTE,
            "",
            all_unseen(original, unseen),
        ]
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", type=Path, default=Path("data/out"))
    ap.add_argument("--emails-only", action="store_true", help="only the original email sections")
    args = ap.parse_args(argv)
    client = LLMClient(get_settings())
    result = classify(REPO_ROOT / "data" / "artwork.pdf", REPO_ROOT / "data" / "spec.xlsx", llm=client)
    scores = run(FIXTURES, result, client)
    holdout = run(FIXTURES / "holdout", result, client)
    first_path = REPO_ROOT / "eval" / "first_run.json"
    first = json.loads(first_path.read_text(encoding="utf-8")) if first_path.exists() else []
    original_path = REPO_ROOT / "eval" / "holdout_first_run.json"
    original = json.loads(original_path.read_text(encoding="utf-8")) if original_path.exists() else []
    unseen_path = REPO_ROOT / "eval" / "holdout2_first_run.json"
    unseen = json.loads(unseen_path.read_text(encoding="utf-8")) if unseen_path.exists() else []
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "eval.json").write_text(json.dumps(scores + holdout, indent=1), encoding="utf-8")
    text = report(scores, first, holdout, original, unseen)
    if not args.emails_only:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from extra_eval import run_all

        extra_lines, extra = run_all(result, client, score, headline, table)
        text += "\n" + "\n".join(extra_lines)
        (args.out / "eval_extra.json").write_text(json.dumps(extra, indent=1, default=str), encoding="utf-8")
    (args.out / "eval.md").write_text(text + "\n", encoding="utf-8")
    (REPO_ROOT / "eval" / "eval.md").write_text(text + "\n", encoding="utf-8")
    print(text)
    for s in scores + holdout:
        for note in s["notes"]:
            if "skipped" in note:
                print(f"WARNING {s['email']}: {note}")
    print(f"\n{client.calls} live LLM call(s), ${client.total_spent():.4f} total spend")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
