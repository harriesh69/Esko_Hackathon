"""Email -> ChangeRequest[] (LLM). Python then checks that everything the model returned is really in the email.

A request that fails a check is not turned into a brief row: it is returned in `rejected` so the user is asked
about that line. Email sentences that produced no request are returned in `not_understood`.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from esko_brief.llm.client import LLMClient, Text
from esko_brief.text_norm import normalize

PROMPT_DIR = Path(__file__).resolve().parent.parent / "llm" / "prompts"
PROMPT_VERSION = "parse_email.v1"

Kind = Literal[
    "net_quantity",
    "ingredient_replace",
    "ingredient_add",
    "ingredient_remove",
    "copy_replace",
    "copy_remove",
    "copy_add",
    "claim_add",
    "claim_remove",
    "barcode",
    "percentage_change",
    "retracted",
    "vague",
    "other",
]
REQUIRED = {
    "net_quantity": ("new_value",),
    "ingredient_replace": ("old_value", "new_value"),
    "ingredient_add": ("new_value",),
    "ingredient_remove": ("old_value",),
    "copy_replace": ("new_value",),  # the old line may be unnamed: the engine asks which one
    "percentage_change": ("target", "new_value"),
    "copy_add": ("new_value",),
}


class ParsedChange(BaseModel):
    kind: Kind
    target: str | None = None
    old_value: str | None = None
    new_value: str | None = None
    email_quote: str


class ParsedEmail(BaseModel):
    changes: list[ParsedChange]


class ChangeRequest(ParsedChange):
    id: str


class Rejected(BaseModel):
    email_quote: str
    reason: str


class EmailResult(BaseModel):
    changes: list[ChangeRequest]
    rejected: list[Rejected]
    retracted: list[str] = []  # withdrawn requests: reported, never acted on
    not_understood: list[str]


def _squash(text: str) -> str:
    return re.sub(r"[\s\"']+", "", normalize(text))


def check_change(change: ParsedChange, email: str) -> str | None:
    """Why the request cannot be trusted, or None."""
    if not _squash(change.email_quote) or _squash(change.email_quote) not in _squash(email):
        return "the quoted line is not in the email"
    quote = _squash(change.email_quote)
    for name in ("target", "old_value", "new_value"):
        value = getattr(change, name)
        if value and _squash(value) not in quote:
            return f"{name} '{value}' is not in the quoted line"
    missing = [n for n in REQUIRED.get(change.kind, ()) if not getattr(change, n)]
    if missing:
        return f"a {change.kind} request needs {' and '.join(missing)}"
    return None


def sentences(email: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])[\"”]?\s+(?=[A-Z])|\n{2,}", email.strip())
    return [" ".join(p.split()) for p in parts if p and p.strip()]


def validate(parsed: ParsedEmail, email: str) -> EmailResult:
    changes, rejected, retracted = [], [], []
    for c in parsed.changes:
        problem = check_change(c, email)
        if not problem and c.kind == "retracted":
            retracted.append(" ".join(c.email_quote.split()))
        elif problem:
            rejected.append(Rejected(email_quote=c.email_quote, reason=problem))
        else:
            changes.append(ChangeRequest(id=f"c{len(changes) + 1}", **c.model_dump()))
    quoted = [_squash(c.email_quote) for c in parsed.changes]
    left = [
        s
        for s in sentences(email)
        if len(s.split()) >= 4 and not any(q in _squash(s) or _squash(s) in q for q in quoted if q)
    ]
    return EmailResult(changes=changes, rejected=rejected, retracted=retracted, not_understood=left)


def parse_email(email: str, client: LLMClient) -> EmailResult:
    """Raises LLMUnavailable / LLMError: there is deliberately no guessing fallback."""
    system = (PROMPT_DIR / f"{PROMPT_VERSION}.md").read_text(encoding="utf-8")
    parsed, _ = client.complete_json("reason", system, [Text(email)], ParsedEmail, PROMPT_VERSION)
    return validate(parsed, email)
