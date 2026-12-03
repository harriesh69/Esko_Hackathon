"""One LLM pass: "what else could this affect?". Everything it adds is AI_SUGGESTED and checked in Python."""

from __future__ import annotations

import re
from pathlib import Path

from pydantic import BaseModel

from esko_brief.llm.client import LLMClient, LLMError, LLMUnavailable, Text
from esko_brief.model.element_llm import failed_guard
from esko_brief.model.elements import ClassifiedPack, LogicalElement
from esko_brief.pipeline.email_parser import ChangeRequest
from esko_brief.pipeline.impact_engine import BriefRow

PROMPT_DIR = Path(__file__).resolve().parent.parent / "llm" / "prompts"
PROMPT_VERSION = "what_else.v1"
MAX_ROWS = 6
NUMBER = re.compile(r"\d+(?:[.,]\d+)?")


class Suggestion(BaseModel):
    element_id: str
    change_id: str
    suggestion: str
    reason: str


class Suggestions(BaseModel):
    items: list[Suggestion]


def _candidates(cp: ClassifiedPack) -> list[LogicalElement]:
    skip = ("dieline_label", "decorative")
    return [e for e in cp.elements if e.visible and e.kind not in skip]


def _describe(e: LogicalElement) -> str:
    return " ".join((e.text or e.identified_as or "").split())[:200]


def propose(
    cp: ClassifiedPack, changes: list[ChangeRequest], rows: list[BriefRow], client: LLMClient
) -> tuple[list[BriefRow], list[str]]:
    """(extra rows, notes on what was dropped or skipped)."""
    if not changes:
        return [], []
    elements = {e.id: e for e in _candidates(cp)}
    covered = {i for r in rows for i in r.element_ids}
    by_change = {c.id: c for c in changes}
    # built from the pack and the email only, so answers and rule changes do not change the cache key
    request = "Requested changes:\n" + "\n".join(
        f"{c.id} {c.kind}: {' '.join(c.email_quote.split())}" for c in changes
    )
    request += "\n\nElements on the pack:\n" + "\n".join(
        f"{e.id} | {e.kind} | {e.panel_name} | {_describe(e)}" for e in elements.values()
    )
    system = (PROMPT_DIR / f"{PROMPT_VERSION}.md").read_text(encoding="utf-8")
    try:
        answer, _ = client.complete_json("reason", system, [Text(request)], Suggestions, PROMPT_VERSION)
    except (LLMUnavailable, LLMError) as exc:
        return [], [f"'what else' pass skipped: {exc}"]

    known_numbers = set(NUMBER.findall(request))
    out, notes, seen = [], [], set()
    for s in answer.items:
        e, c = elements.get(s.element_id), by_change.get(s.change_id)
        problem = None
        if e is None or c is None:
            problem = "unknown element or change id"
        elif e.id in covered or e.id in seen:
            problem = "element already has a row"
        elif set(NUMBER.findall(f"{s.suggestion} {s.reason}")) - known_numbers:
            problem = "it states a number that is not in the inputs"
        elif e.text and (failed := failed_guard(e.kind, e.text)):
            problem = f"element does not pass the {e.kind} guard ({failed})"
        if problem:
            notes.append(f"dropped suggestion for {s.element_id}: {problem}")
            continue
        seen.add(e.id)
        out.append(
            BriefRow(
                key=f"ai.{e.id}",
                element=e.kind.replace("_", " ").capitalize(),
                current=_describe(e) or "(graphic)",
                new=s.suggestion,
                location=f"{e.panel_name} ({e.id})",
                reason=s.reason,
                source=f'Email: "{" ".join(c.email_quote.split())}"; AI suggestion, confirm',
                confidence="AI_SUGGESTED",
                element_ids=[e.id],
                change_ids=[c.id],
            )
        )
        if len(out) == MAX_ROWS:
            break
    return out, notes
