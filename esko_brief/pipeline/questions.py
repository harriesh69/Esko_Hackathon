"""Questions for the user. Ids are built from the change and the topic, so answers survive a rebuild."""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, Field

from esko_brief.rules_loader import load_rules

DESIGNER = "designer"  # "leave for designer to confirm"


class Question(BaseModel):
    id: str
    text: str
    why: str
    group: Literal["must_answer", "confirm_default"] = "must_answer"
    default: str | None = None  # applied only when the user confirms it
    options: list[str] = Field(default_factory=list)
    numeric: bool = False
    answer: str | None = None
    problem: str | None = None  # why the given answer was not accepted
    blocks: list[str] = Field(default_factory=list)  # row keys


class Questions:
    def __init__(self, answers: dict[str, str] | None = None):
        # YAML reads a bare yes / no as a boolean
        self.answers = {
            k: ("yes" if v else "no") if isinstance(v, bool) else str(v).strip()
            for k, v in (answers or {}).items()
        }
        self.items: dict[str, Question] = {}

    def ask(
        self,
        qid: str,
        text: str,
        why: str,
        *,
        default: str | None = None,
        options: list[str] | None = None,
        numeric: bool = False,
        min_values: int = 0,
    ) -> str | None:
        """Register the question; return the accepted answer, or None while it is open."""
        q = self.items.get(qid)
        if q is None:
            q = Question(
                id=qid,
                text=text,
                why=load_rules("impacts.yaml")["why"].get(why, why),
                group="confirm_default" if default else "must_answer",
                default=default,
                options=options or [],
                numeric=numeric,
            )
            self.items[qid] = q
            value = self.answers.get(qid)
            if value:
                if numeric and value != DESIGNER and _positive(value) is None:
                    q.problem = f"'{value}' is not a positive number"
                elif q.options and value not in [*q.options, DESIGNER]:
                    q.problem = f"'{value}' is not one of the options"
                elif min_values and value != DESIGNER and _bare_numbers(value, min_values):
                    q.problem = (
                        f"'{value}' is not a set of lab values. Enter at least {min_values} as "
                        "'name value unit', for example 'Calories 160, Total Fat 7g, Sodium 20mg', "
                        "point to the lab report, or leave it for the designer."
                    )
                else:
                    q.answer = value
        return q.answer

    def blocks(self, qid: str, row_key: str) -> None:
        q = self.items.get(qid)
        if q and row_key not in q.blocks:
            q.blocks.append(row_key)


def _positive(value: str) -> float | None:
    try:
        number = float(value.replace(",", ".").rstrip("% "))
    except ValueError:
        return None
    return number if number > 0 else None


# a nutrient name followed by a number, e.g. "Total Fat 7g", "Calories: 160", "Sodium 20 mg"
_LABELLED = re.compile(
    r"[A-Za-z][A-Za-z .()-]*?:?\s*\d+(?:[.,]\d+)?\s*(?:mcg|mg|g|kcal|kj|%)?", re.IGNORECASE
)


def _bare_numbers(value: str, needed: int) -> bool:
    """True for an answer with numbers that do not read as labelled values ("1", "160, 7").

    Text with no numbers is a pointer (e.g. "see lab report") and is accepted."""
    return bool(re.search(r"\d", value)) and len(_LABELLED.findall(value)) < needed
