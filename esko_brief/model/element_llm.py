"""AI_SUGGESTED classification of what rules could not decide: leftover text, and graphic marks (vision).

Everything set here has confidence AI_SUGGESTED and must be confirmed by a person. The model only picks a kind /
name; any numbers (net quantity etc.) are still parsed from the artwork text by the deterministic parsers.
If the LLM is unavailable, elements stay UNCLASSIFIED and an LLM_UNAVAILABLE warning is recorded.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Literal

import pymupdf
from pydantic import BaseModel

from esko_brief.llm.client import Image, LLMClient, LLMUnavailable, Text
from esko_brief.model.element_builder import _parse_contents  # same parsers as the rule path
from esko_brief.model.elements import ClassifiedPack, LogicalElement
from esko_brief.model.pack_model import PackModel
from esko_brief.pdf_util import center, union_bbox
from esko_brief.rules_loader import load_rules
from esko_brief.spec.spec_reader import SpecModel

PROMPT_DIR = Path(__file__).resolve().parent.parent / "llm" / "prompts"
CLASSIFY_VERSION = "classify_blocks.v1"
MARKS_VERSION = "identify_marks.v1"
CROP_DPI = 200
CROP_PAD = 4.0
LOCKUP_MARGIN = 6.0  # pt: text this close to a logo graphic is part of the logo lockup

TextKind = Literal[
    "product_name",
    "brand",
    "marketing_copy",
    "claim_text",
    "claim_badge",
    "net_qty",
    "ingredients",
    "allergen",
    "dietary",
    "manufacturer",
    "storage",
    "logo",
    "other_text",
    "unsure",
]


class TextAnswer(BaseModel):
    element_id: str
    kind: TextKind
    reason: str


class TextAnswers(BaseModel):
    items: list[TextAnswer]


class MarkAnswer(BaseModel):
    region_id: str
    kind: Literal["logo", "certification_mark", "recycling_mark", "other", "unsure"]
    label: str
    reason: str


class MarkAnswers(BaseModel):
    items: list[MarkAnswer]


def _prompt(version: str) -> str:
    return (PROMPT_DIR / f"{version}.md").read_text(encoding="utf-8")


def _neighbours(el: LogicalElement, cp: ClassifiedPack, n: int = 3) -> list[str]:
    cx, cy = center(el.bbox)
    others = [
        o
        for o in cp.elements
        if o.id != el.id and o.panel_id == el.panel_id and o.kind not in ("dieline_label", "decorative")
    ]

    def dist(o):
        ox, oy = center(o.bbox)
        return (ox - cx) ** 2 + (oy - cy) ** 2

    out = []
    for o in sorted(others, key=dist)[:n]:
        text = " ".join(o.text.split())[:60]
        out.append(f"{o.kind}: {text}" if text else f"{o.kind} (graphic)")
    return out


def failed_guard(kind: str, text: str) -> str | None:
    """What the text lacks to be plausible as `kind` (rules/ai_guards.yaml), or None if it passes."""
    guard = load_rules("ai_guards.yaml")["guards"].get(kind)
    flat = " ".join(text.split())
    if guard is None or any(re.search(p, flat) for p in guard["any_of"]):
        return None
    return guard["requires"]


def classify_text_with_llm(cp: ClassifiedPack, model: PackModel, client: LLMClient) -> None:
    todo = [e for e in cp.elements if e.kind == "unclassified" and e.confidence == "UNCLASSIFIED" and e.text]
    if not todo:
        return
    pdp = {p.id for p in model.panels if p.is_pdp}
    by_key = {f"t{i}": e for i, e in enumerate(todo, start=1)}
    lines = []
    for key, e in by_key.items():
        lines.append(
            f"id: {key}\n  text: {' '.join(e.text.split())}\n  panel: {e.panel_name}"
            f"{' (principal display panel)' if e.panel_id in pdp else ''}\n  font size: {e.font_size}\n"
            f"  nearby: {'; '.join(_neighbours(e, cp)) or 'nothing'}"
        )
    try:
        answers, meta = client.complete_json(
            "classify", _prompt(CLASSIFY_VERSION), [Text("\n\n".join(lines))], TextAnswers, CLASSIFY_VERSION
        )
    except LLMUnavailable as exc:
        cp.warn(
            "LLM_UNAVAILABLE",
            f"text classification skipped: {exc}; elements stay UNCLASSIFIED",
            [e.id for e in todo],
        )
        return
    seen: set[str] = set()
    for a in answers.items:
        e = by_key.get(a.element_id)
        if e is None or a.element_id in seen:
            cp.warn("LLM_BAD_ID", f"model returned an unknown or repeated id '{a.element_id}'; ignored")
            continue
        seen.add(a.element_id)
        if a.kind == "unsure":
            e.reason = f"model unsure: {a.reason}"
            continue
        failed = failed_guard(a.kind, e.text)
        if failed:
            e.reason = f"AI suggestion '{a.kind}' rejected: needs {failed}"
            cp.warn(
                "AI_SUGGESTION_REJECTED",
                f"{e.id}: suggested '{a.kind}'; model reason: {a.reason}; failed guard: needs {failed}",
                [e.id],
            )
            continue
        e.kind, e.confidence, e.reason = a.kind, "AI_SUGGESTED", a.reason
        e.rule_id = f"llm:{CLASSIFY_VERSION}:{meta.model}"
        _parse_contents_for(cp, e)
    missing = [by_key[k].id for k in by_key if k not in seen]
    if missing:
        cp.warn("LLM_NO_ANSWER", f"model gave no answer for {len(missing)} elements", missing)


def _parse_contents_for(cp: ClassifiedPack, e: LogicalElement) -> None:
    class _Out:  # _parse_contents only needs .out.warn
        out = cp

    _parse_contents(_Out(), e)


def _crop(page: pymupdf.Page, bbox) -> bytes:
    r = (pymupdf.Rect(bbox) + (-CROP_PAD, -CROP_PAD, CROP_PAD, CROP_PAD)) & page.rect
    return page.get_pixmap(dpi=CROP_DPI, clip=r, alpha=False).tobytes("png")


def mark_candidates(spec: SpecModel | None) -> list[str]:
    names = list(load_rules("marks.yaml")["candidates"])
    if spec:
        brand = spec.get("brand")
        if brand:
            names.append(f"{brand.value} brand logo")
        claims = spec.get("claims")
        if claims:
            names.extend(c.strip() for c in claims.value.split(";") if c.strip())
    return list(dict.fromkeys(names))


def identify_marks_with_llm(
    cp: ClassifiedPack, page: pymupdf.Page, spec: SpecModel | None, client: LLMClient
) -> None:
    todo = [e for e in cp.elements if e.kind == "mark" and e.confidence == "UNCLASSIFIED"]
    if not todo:
        return
    by_key = {f"r{i}": e for i, e in enumerate(todo, start=1)}
    parts: list = [Text("Candidate names:\n- " + "\n- ".join(mark_candidates(spec)))]
    try:
        for key, e in by_key.items():
            parts += [
                Text(f"region id: {key} (on {e.panel_name or 'no panel'})"),
                Image(_crop(page, e.union_bbox)),
            ]
        answers, meta = client.complete_json(
            "vision", _prompt(MARKS_VERSION), parts, MarkAnswers, MARKS_VERSION
        )
    except LLMUnavailable as exc:
        cp.warn(
            "LLM_UNAVAILABLE",
            f"mark identification skipped: {exc}; marks stay UNIDENTIFIED",
            [e.id for e in todo],
        )
        return
    seen: set[str] = set()
    for a in answers.items:
        e = by_key.get(a.region_id)
        if e is None or a.region_id in seen:
            cp.warn("LLM_BAD_ID", f"model returned an unknown or repeated region id '{a.region_id}'; ignored")
            continue
        seen.add(a.region_id)
        if a.kind == "unsure":
            e.reason = f"model unsure: {a.reason}"
            continue
        e.kind = {
            "logo": "logo",
            "certification_mark": "mark",
            "recycling_mark": "mark",
            "other": "decorative",
        }[a.kind]
        e.mark_type = a.kind
        e.identified_as = a.label
        e.confidence = "AI_SUGGESTED"
        e.rule_id = f"llm:{MARKS_VERSION}:{meta.model}"
        e.reason = a.reason
    missing = [by_key[k].id for k in by_key if k not in seen]
    if missing:
        cp.warn("LLM_NO_ANSWER", f"model gave no answer for {len(missing)} marks", missing)


def merge_logo_lockups(cp: ClassifiedPack) -> None:
    """Text inside, or within LOCKUP_MARGIN of, a logo graphic joins that logo element.

    Text that rules or the content sheet already identified, and dieline labels, is never absorbed.
    """
    logos = [e for e in cp.elements if e.kind == "logo" and e.identified_as and e.graphic_ids]
    regions = {e.id: e.bbox for e in logos}  # graphic only, so absorbed text never widens the reach
    absorbed: set[str] = set()
    for t in cp.elements:
        if not t.text or t.identified_as or t.confidence == "RULE" or t.spec_key or t.kind == "dieline_label":
            continue
        near = [(_gap(regions[g.id], t.bbox), g) for g in logos if g.panel_id == t.panel_id]
        near = [(d, g) for d, g in near if d <= LOCKUP_MARGIN]
        if not near:
            continue
        logo = min(near, key=lambda pair: pair[0])[1]
        logo.text = " ".join(filter(None, [logo.text, " ".join(t.text.split())]))
        logo.bbox = union_bbox([logo.bbox, t.bbox])
        logo.union_bbox = union_bbox([logo.union_bbox, t.union_bbox])
        logo.block_ids += t.block_ids
        logo.line_ids += t.line_ids
        logo.graphic_ids += t.graphic_ids
        logo.copies += t.copies
        logo.reason += f" | lockup includes text '{' '.join(t.text.split())}'"
        absorbed.add(t.id)
    cp.elements = [e for e in cp.elements if e.id not in absorbed]
    # a rejected text suggestion no longer matters once the text belongs to a logo
    cp.warnings = [
        w for w in cp.warnings if not (w.code == "AI_SUGGESTION_REJECTED" and set(w.item_ids) <= absorbed)
    ]


def _gap(a, b) -> float:
    """Largest horizontal or vertical distance between two boxes (0 when they overlap)."""
    return max(0.0, a[0] - b[2], b[0] - a[2], a[1] - b[3], b[1] - a[3])
