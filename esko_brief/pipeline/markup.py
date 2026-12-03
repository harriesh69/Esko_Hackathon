"""A marked-up artwork PDF -> change requests, the same ones an email produces.

Brand managers often mark up the PDF instead of writing an email: a strike-out with the new text in its
comment, a highlight with a note, a sticky note on an element. Each comment already points at an element,
so its location is known. Clear instructions are read by rules (no model): "replace with X", "delete",
"add X", a bare replacement text, "leave empty" on a barcode. Anything else is passed to the email parser,
which needs the model; offline, it is reported as not understood rather than guessed.
"""

from __future__ import annotations

import re
from pathlib import Path

import pymupdf
from pydantic import BaseModel

from esko_brief.llm.client import LLMClient, LLMUnavailable
from esko_brief.model.elements import LogicalElement
from esko_brief.pipeline.email_parser import EmailResult, ParsedChange, ParsedEmail, parse_email, validate
from esko_brief.text_norm import words

MARKING = {
    "StrikeOut": "strike-out",
    "Highlight": "highlight",
    "Underline": "underline",
    "Squiggly": "underline",
}
NOTES = {"Text": "note", "FreeText": "text box", "Caret": "insert mark", "Square": "box", "Circle": "circle"}
QUANTITY = re.compile(r"\b\d+(?:[.,]\d+)?\s?(?:g|kg|mg|oz|lb|ml|l|fl ?oz)\b", re.I)
REMOVE = re.compile(
    r"^\s*(?:please\s+)?(?:delete|remove|drop|take (?:it |this )?out|cut)\b(?:\s+(?:it|this))?[.!]?\s*$", re.I
)
REPLACE = re.compile(
    r"^\s*(?:please\s+)?(?:replace|change|update|swap)(?:\s+(?:it|this|with))?\s+(?:with|to|by|for)\s+(.+)$",
    re.I,
)
ARROW = re.compile(r"^\s*(?:->|→|=>)\s*(.+)$")
ADD = re.compile(r"^\s*(?:please\s+)?add\s+(.+)$", re.I)
EMPTY_BARCODE = re.compile(
    r"\b(?:leave|keep)\b.*\b(?:empty|blank)\b|\bplaceholder\b|\bnew (?:bar ?code|upc|gtin)\b", re.I
)
NOT_A_VALUE = re.compile(r"\?|^\s*(?:please|check|can|could|should|is|are|why|what|make|move|fix)\b", re.I)


class Comment(BaseModel):
    n: int
    type: str  # strike-out, highlight, note, ...
    marked: str  # the artwork text under a strike-out / highlight; the element's text for a note
    comment: str
    rect: tuple[float, float, float, float]
    element_id: str | None = None


class MarkupResult(BaseModel):
    comments: list[Comment]
    text: str  # the comments written out as a request: what the brief quotes
    email: EmailResult
    by_rule: int
    by_model: int


def _clean(text: str) -> str:
    return " ".join((text or "").split())


def _marked_text(page: pymupdf.Page, annot: pymupdf.Annot, all_words) -> str:
    verts = annot.vertices or []
    quads = [pymupdf.Quad(verts[i : i + 4]).rect for i in range(0, len(verts) - 3, 4)] or [annot.rect]
    picked = []
    for w in all_words:
        r = pymupdf.Rect(w[:4])
        if r.is_empty:
            continue
        if any((r & q).get_area() >= 0.5 * r.get_area() for q in quads):
            picked.append(w)
    picked.sort(key=lambda w: (w[5], w[6], w[7]))
    return _clean(" ".join(w[4] for w in picked))


def read_comments(pdf: bytes | Path) -> list[Comment]:
    """Every comment on page 1. Replies (Acrobat's 'replace text' is a strike-out plus a reply) are merged."""
    doc = pymupdf.open(stream=pdf, filetype="pdf") if isinstance(pdf, bytes) else pymupdf.open(pdf)
    page = doc[0]
    all_words = page.get_text("words")
    found: dict[int, Comment] = {}
    replies: list[tuple[int, str]] = []
    for annot in page.annots() or []:
        kind = annot.type[1]
        content = _clean(annot.info.get("content", ""))
        if annot.irt_xref and kind not in MARKING:
            replies.append((annot.irt_xref, content))
            continue
        if kind in MARKING:
            marked = _marked_text(page, annot, all_words)
        elif kind in NOTES and content:
            marked = ""
        else:
            continue
        found[annot.xref] = Comment(n=0, type=MARKING.get(kind) or NOTES[kind], marked=marked, comment=content,
                                    rect=tuple(annot.rect))  # fmt: skip
    for parent, content in replies:
        if parent in found and content:
            c = found[parent]
            c.comment = _clean(f"{c.comment} {content}")
    doc.close()
    out = sorted(found.values(), key=lambda c: (round(c.rect[1] / 20), c.rect[0]))
    for k, c in enumerate(out, 1):
        c.n = k
    return out


def clean_artwork(pdf: bytes) -> bytes:
    """The artwork without its comments, for the analysis (comments must not change what is printed)."""
    doc = pymupdf.open(stream=pdf, filetype="pdf")
    for page in doc:
        for annot in list(page.annots() or []):
            page.delete_annot(annot)
    data = doc.tobytes(garbage=1)
    doc.close()
    return data


def attach(comments: list[Comment], elements: list[LogicalElement]) -> None:
    """The element each comment points at: the visible one it overlaps most, else the nearest within 40 pt."""
    visible = [e for e in elements if e.visible and e.kind not in ("dieline_label", "decorative")]
    for c in comments:
        r = pymupdf.Rect(c.rect)
        scored = [
            ((r & pymupdf.Rect(e.bbox)).get_area(), -pymupdf.Rect(e.bbox).get_area(), e) for e in visible
        ]
        best = max(scored, key=lambda s: (s[0], s[1]), default=None)
        if best and best[0] > 0:
            c.element_id = best[2].id
        else:
            centre = (r.tl + r.br) / 2
            near = min(visible, key=lambda e: _dist(pymupdf.Rect(e.bbox), centre), default=None)
            if near is not None and _dist(pymupdf.Rect(near.bbox), centre) <= 40:
                c.element_id = near.id
        if c.element_id and not c.marked:
            e = next(e for e in visible if e.id == c.element_id)
            c.marked = _clean(e.text)


def _dist(rect: pymupdf.Rect, p: pymupdf.Point) -> float:
    dx = max(rect.x0 - p.x, 0, p.x - rect.x1)
    dy = max(rect.y0 - p.y, 0, p.y - rect.y1)
    return (dx * dx + dy * dy) ** 0.5


def _line(c: Comment) -> str:
    marked = f' on "{c.marked}"' if c.marked else ""
    return f"Comment {c.n} ({c.type}){marked}: {c.comment or '(no text)'}"


def _new_value(comment: str, is_marking: bool) -> str | None:
    for pattern in (REPLACE, ARROW):
        m = pattern.match(comment)
        if m:
            return m.group(1).strip().strip("\"'“”").rstrip(".")
    quoted = re.fullmatch(r"\s*[\"“](.+)[\"”]\s*", comment)
    if quoted:
        return quoted.group(1)
    # Acrobat's 'replace text' leaves the replacement alone in the comment
    if is_marking and comment and len(comment.split()) <= 15 and not NOT_A_VALUE.search(comment):
        return comment.rstrip(".") if not QUANTITY.search(comment) else comment
    return None


def _item(element: LogicalElement, marked: str):
    if not element.ingredients:
        return None
    key = "".join(words(marked))
    for item in element.ingredients.items:
        name, raw = "".join(words(item.name)), "".join(words(item.raw))
        if name and (name in key or key in raw):
            return item
    return None


def by_rules(c: Comment, element: LogicalElement | None) -> ParsedChange | None:
    """The change a clear comment asks for, or None when it needs reading by the model."""
    quote, kind = _line(c), element.kind if element else ""
    marking = c.type in MARKING.values()
    if kind == "barcode" and EMPTY_BARCODE.search(c.comment):
        return ParsedChange(kind="barcode", email_quote=quote)
    removing = (marking and c.type == "strike-out" and not c.comment) or bool(REMOVE.match(c.comment))
    added = ADD.match(c.comment)
    new = None if removing or added else _new_value(c.comment, marking)
    if not (removing or added or new):
        return None
    if added:
        value = added.group(1).strip().rstrip(".")
        if kind == "ingredients":
            return ParsedChange(kind="ingredient_add", new_value=value, email_quote=quote)
        return ParsedChange(kind="copy_add", new_value=value, email_quote=quote)
    if not c.marked:
        return None
    if kind == "ingredients":
        item = _item(element, c.marked)
        if item is None:
            return None
        if removing:
            return ParsedChange(kind="ingredient_remove", old_value=item.name, email_quote=quote)
        if re.fullmatch(r"\d+(?:[.,]\d+)?\s?%", new or ""):
            return ParsedChange(kind="percentage_change", target=item.name, new_value=new, email_quote=quote)
        return ParsedChange(kind="ingredient_replace", old_value=item.name, new_value=new, email_quote=quote)
    if kind == "net_qty" or (new and QUANTITY.fullmatch(new.strip()) and QUANTITY.search(c.marked)):
        if new:
            return ParsedChange(kind="net_quantity", old_value=c.marked, new_value=new, email_quote=quote)
        return None
    if kind in ("claim_badge", "claim_text", "mark") and removing:
        return ParsedChange(kind="claim_remove", target=c.marked, email_quote=quote)
    if removing:
        return ParsedChange(kind="copy_remove", old_value=c.marked, email_quote=quote)
    return ParsedChange(kind="copy_replace", old_value=c.marked, new_value=new, email_quote=quote)


def read_markup(pdf: bytes, elements: list[LogicalElement], client: LLMClient | None) -> MarkupResult:
    comments = read_comments(pdf)
    attach(comments, elements)
    by_id = {e.id: e for e in elements}
    for (
        c
    ) in comments:  # part of an ingredient marked ("(79%)"): quote the whole item, so its name is in the line
        e = by_id.get(c.element_id or "")
        item = _item(e, c.marked) if e is not None and e.kind == "ingredients" and c.marked else None
        if item is not None and "".join(words(item.name)) not in "".join(words(c.marked)):
            c.marked = _clean(item.raw)
    ruled, free = [], []
    for c in comments:
        change = by_rules(c, by_id.get(c.element_id or ""))
        (ruled.append(change) if change else free.append(c))
    lines = [_line(c) for c in comments]
    text = "\n".join(lines)
    result = validate(ParsedEmail(changes=ruled), text)
    by_model = 0
    if free and client is not None:
        free_text = "\n".join(_line(c) for c in free)
        try:
            extra = parse_email(free_text, client)
            by_model = len(extra.changes)
            offset = len(result.changes)
            for k, ch in enumerate(extra.changes, 1):
                ch.id = f"c{offset + k}"
            result.changes += extra.changes
            result.rejected += extra.rejected
            result.not_understood = extra.not_understood
        except LLMUnavailable:
            result.not_understood = [f"{_line(c)} (needs the model; offline)" for c in free]
    else:
        result.not_understood = [_line(c) for c in free]
    return MarkupResult(comments=comments, text=text, email=result, by_rule=len(ruled), by_model=by_model)


def add_comments(pdf: bytes | Path, specs: list[dict]) -> bytes:
    """Mark up a PDF: each spec is {type: strike-out|highlight|note, text: artwork text to find, comment}.

    Used for the demo file and in tests; the result opens in any PDF viewer with the comments in place."""
    doc = pymupdf.open(stream=pdf, filetype="pdf") if isinstance(pdf, bytes) else pymupdf.open(pdf)
    page = doc[0]
    for spec in specs:
        hits = _occurrence(page.search_for(spec["text"], quads=True), spec.get("occurrence", 1))
        if not hits:
            raise ValueError(f"text not found on the artwork: {spec['text']!r}")
        if spec["type"] == "strike-out":
            annot = page.add_strikeout_annot(hits)
        elif spec["type"] == "highlight":
            annot = page.add_highlight_annot(hits)
        else:
            annot = page.add_text_annot(hits[0].rect.tr, spec["comment"], icon="Comment")
        annot.set_info(content=spec.get("comment", ""), title=spec.get("author", "Brand team"))
        annot.update()
    data = doc.tobytes(garbage=1)
    doc.close()
    return data


def _occurrence(quads: list, n: int) -> list:
    """The quads of the n-th match: one match that wraps gives one quad per line, on consecutive lines."""
    groups: list[list] = []
    for q in quads:
        last = groups[-1][-1].rect if groups else None
        same_line = last is not None and abs(q.rect.y0 - last.y0) < 1 and q.rect.x0 >= last.x1 - 1
        next_line = last is not None and last.y0 + 1 < q.rect.y0 <= last.y0 + 1.6 * max(last.height, 1)
        if same_line or next_line:
            groups[-1].append(q)
        else:
            groups.append([q])
    return groups[n - 1] if 0 < n <= len(groups) else []


DEMO = Path(__file__).resolve().parents[2] / "data" / "demo" / "markup.yaml"


def demo_markup(artwork: Path, spec_file: Path = DEMO) -> bytes:
    """The demo marked-up artwork: the comments listed in data/demo/markup.yaml, added to the artwork."""
    import yaml

    spec = yaml.safe_load(spec_file.read_text(encoding="utf-8"))
    return add_comments(
        artwork, [{**c, "author": spec.get("author", "Brand team")} for c in spec["comments"]]
    )
