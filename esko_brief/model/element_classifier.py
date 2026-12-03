"""Rule-based classification of text elements.

1. Text-pattern rules (rules/element_kinds.yaml) decide first. They do not need the content sheet, so text that
   differs from the sheet is still classified and can be diffed.
2. The content sheet then CONFIRMS: if the element's normalized text equals a spec field's value, the element
   records `spec_key` and the rule id gains `+spec_match:<key>`. If no pattern matched, the spec match alone
   decides (`spec_match:<key>`). If pattern and spec disagree, the pattern wins and a warning is recorded.
3. Anything still undecided stays UNCLASSIFIED for the LLM step (AI_SUGGESTED) - never guessed here.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import cache

from esko_brief.rules_loader import load_rules
from esko_brief.spec.spec_reader import SpecModel
from esko_brief.text_norm import join_lines, normalize


@dataclass
class TextFeatures:
    text: str
    font_ratio: float  # element font size / median artwork font size on its panel
    inside_badge: bool


@dataclass
class Decision:
    kind: str | None
    rule_id: str | None
    reason: str
    spec_key: str | None = None
    conflict: str | None = None


@cache
def _rules():
    cfg = load_rules("element_kinds.yaml")
    terms = [re.compile(t, re.I) for t in cfg["claim_terms"]]
    rules = []
    for r in cfg["rules"]:
        rules.append({**r, "_re": re.compile(r["text"], re.I) if r.get("text") else None})
    return terms, rules


def claim_hits(text: str) -> int:
    terms, _ = _rules()
    norm = normalize(text)
    return sum(1 for t in terms if t.search(norm))


def match_rules(f: TextFeatures) -> tuple[str, str] | None:
    """(kind, rule_id) of the first matching pattern rule, or None."""
    _, rules = _rules()
    # rules see the text with its punctuation (sentence-ending rules need the final "!" / ".")
    norm = re.sub(r"\s+", " ", join_lines(f.text)).strip().casefold()
    n_words = len(norm.split())
    hits = None
    for r in rules:
        if r["_re"] is not None and not r["_re"].search(norm):
            continue
        if "min_words" in r and n_words < r["min_words"]:
            continue
        if "max_words" in r and n_words > r["max_words"]:
            continue
        if "min_font_ratio" in r and f.font_ratio < r["min_font_ratio"]:
            continue
        if r.get("inside_badge") and not f.inside_badge:
            continue
        if "min_hits" in r:
            hits = claim_hits(f.text) if hits is None else hits
            if hits < r["min_hits"]:
                continue
        return r["kind"], r["id"]
    return None


def spec_match(text: str, spec: SpecModel | None) -> tuple[str, str] | None:
    """(spec key, artwork kind) when the text equals a spec field value (normalized), else None."""
    if spec is None:
        return None
    for fld in spec.fields:
        if not fld.artwork_kind or not fld.value:
            continue
        if fld.compare == "claims":
            for claim in re.split(r"\s*;\s*", fld.value):
                c = normalize(re.sub(r"\(.*?\)", "", claim))
                if c and normalize(text) == c:
                    return fld.key, "claim_text"
            continue
        if normalize(text, fld.strip_prefix) == normalize(fld.value, fld.strip_prefix):
            return fld.key, fld.artwork_kind
    return None


def classify_text(f: TextFeatures, spec: SpecModel | None) -> Decision:
    pattern = match_rules(f)
    sm = spec_match(f.text, spec)
    if pattern and sm:
        kind, rid = pattern
        key, spec_kind = sm
        same = spec_kind == kind or {spec_kind, kind} <= {"claim_text", "claim_badge"}
        if same:
            return Decision(
                kind, f"{rid}+spec_match:{key}", f"pattern '{rid}', confirmed by spec field '{key}'", key
            )
        return Decision(
            kind,
            rid,
            f"pattern '{rid}'",
            None,
            conflict=f"text equals spec field '{key}' (kind {spec_kind}) but pattern says {kind}; pattern kept",
        )
    if pattern:
        kind, rid = pattern
        return Decision(kind, rid, f"pattern '{rid}'")
    if sm:
        key, spec_kind = sm
        return Decision(spec_kind, f"spec_match:{key}", f"text equals content-sheet field '{key}'", key)
    return Decision(None, None, "no rule matched")
