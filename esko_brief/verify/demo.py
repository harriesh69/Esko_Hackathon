"""A synthetic 'version 2' of the artwork for demonstrating verify mode. Clearly labelled as a demo.

It applies the brief's replacements as a designer would, then makes three deliberate mistakes so the check has
something to find: the back-panel net weight is not updated, the old barcode is left in, and a typo is
introduced in a line the brief says not to change.
"""

from __future__ import annotations

from pathlib import Path

from esko_brief.pipeline.classify import ClassifyResult
from esko_brief.pipeline.impact_engine import BriefRow
from esko_brief.preview.plan import Edit, plan
from esko_brief.preview.render import render_after

KEPT_KINDS = ("storage", "manufacturer", "allergen", "dietary")  # a line the brief says not to change
MISTAKES = (
    "the back-panel net weight was not updated",
    "the old barcode was left in",
    "a typo was introduced in a line the brief says not to change",
)


def demo_v2(result: ClassifyResult, rows: list[BriefRow], pdf: Path | bytes) -> tuple[bytes, list[str]]:
    """(PDF bytes, the mistakes planted)."""
    edits, _ = plan(rows, result.elements.elements, result.ctx.art_doc[0], result.model.panels)
    done = [e for e in edits if e.mode in ("replace", "remove") and e.kind != "net_qty"]
    planted = [MISTAKES[0], MISTAKES[1]]
    changing = {i for r in rows for i in r.element_ids}
    kept = next((e for e in result.elements.elements
                 if e.kind in KEPT_KINDS and e.visible and e.id not in changing and _longest(e.text)), None)  # fmt: skip
    if kept is not None:
        word = _longest(kept.text)
        typo = word[: len(word) // 2] + word[len(word) // 2 + 1 :]  # one letter dropped
        text = " ".join(kept.text.split()).replace(word, typo, 1)
        done.append(Edit(rows=[], element_id=kept.id, kind=kept.kind, mode="replace", bbox=kept.bbox,
                         text=text, words=[tuple(b) for _, b in _own(result, kept)]))  # fmt: skip
        planted.append(f"{MISTAKES[2]} ({kept.kind}: '{word}' -> '{typo}')")
    doc, _ = render_after(pdf, done, None, (), title="")
    data = doc.tobytes(garbage=3, deflate=True)
    doc.close()
    return data, planted


def _own(result: ClassifyResult, element):
    from esko_brief.export.boxes import own_words

    return own_words(result.ctx.art_doc[0], element)


def _longest(text: str) -> str:
    alpha = [w.strip(".,;:()") for w in text.split()]
    alpha = [w for w in alpha if w.isalpha() and len(w) >= 6]
    return max(alpha, key=len, default="")
