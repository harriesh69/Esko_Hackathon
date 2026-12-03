"""Text: PyMuPDF texttrace spans -> deduplicated spans -> logical lines -> blocks.

Why glyph-level: Esko artwork often places headings one glyph at a time along a curve, uses tracked
("letter-spaced") type, justifies paragraphs with large gaps, and draws text twice (fill + stroke).
Lines are built by chaining glyphs in draw order along their baseline direction, so all of these come out
as normal words. Word spaces come from explicit space glyphs or from gaps that are wide *relative to the
line's own letter spacing*.
"""

from __future__ import annotations

import math
import re
import statistics
from collections import Counter
from dataclasses import dataclass

import pymupdf

from esko_brief.extract.pdf_layers import span_text
from esko_brief.model.pack_model import BBox, Glyph, Span, TextBlock, TextLine

RENDER = {0: "fill", 1: "stroke", 3: "invisible"}


# ------------------------------------------------------------------------------------------------- spans


def read_spans(
    raw_spans: list[dict],
    chains: list[list[int]],
    roles: list[str],
    ocg_names: dict[int, str],
    page_rect: pymupdf.Rect,
) -> list[Span]:
    out: list[Span] = []
    per_seq: Counter = Counter()
    for s, chain, role in zip(raw_spans, chains, roles, strict=True):
        seq = s["seqno"]
        per_seq[seq] += 1
        chars = [Glyph(c=chr(c[0]), origin=(c[2][0], c[2][1]), bbox=tuple(c[3])) for c in s["chars"]]
        out.append(
            Span(
                id=f"s{seq}_{per_seq[seq]}",
                seqno=seq,
                render=RENDER.get(s["type"], "fill"),
                text=span_text(s),
                font=s.get("font", ""),
                size=float(s["size"]),
                color=tuple(round(float(v), 4) for v in (s.get("color") or (0,))),
                dir=(float(s["dir"][0]), float(s["dir"][1])),
                bbox=tuple(s["bbox"]),
                chars=chars,
                off_page=not pymupdf.Rect(s["bbox"]).intersects(page_rect),
                ocg_xref=chain[-1] if chain else None,
                ocg_name=ocg_names.get(chain[-1]) if chain else None,
                ocg_chain=list(chain),
                layer_role=role,
            )
        )
    return out


def _dup_key(s: Span) -> tuple:
    return (s.text, tuple(round(v * 2) / 2 for v in s.bbox), s.ocg_xref, s.layer_role)


def dedupe_spans(spans: list[Span]) -> list[Span]:
    """Merge fill/stroke pairs of the same text into one span; mark identical copies with duplicate_of.

    Returns the spans that carry content (no stroke twins). Copies are kept but flagged.
    """
    kept: list[Span] = []
    first_by_key: dict[tuple, Span] = {}
    for s in spans:
        if s.render == "invisible" or not s.text.strip():
            kept.append(s)
            continue
        key = _dup_key(s)
        first = first_by_key.get(key)
        if first is None:
            first_by_key[key] = s
            kept.append(s)
        elif {first.render, s.render} == {"fill", "stroke"} and first.duplicate_of is None:
            first.render = "fill+stroke"
            if s.render == "fill":
                first.color = s.color
        else:
            s.duplicate_of = first.id
            kept.append(s)
    return kept


# ------------------------------------------------------------------------------------------------- lines


@dataclass
class _G:
    c: str
    ox: float
    oy: float
    bbox: BBox
    dx: float
    dy: float
    size: float
    span: Span

    @property
    def is_space(self) -> bool:
        return not self.c.strip()

    def advance(self) -> float:
        """Extent of the glyph along its baseline direction, measured from its origin."""
        x0, y0, x1, y1 = self.bbox
        return max((cx - self.ox) * self.dx + (cy - self.oy) * self.dy for cx in (x0, x1) for cy in (y0, y1))


def _angle(a: _G, b: _G) -> float:
    dot = max(-1.0, min(1.0, a.dx * b.dx + a.dy * b.dy))
    return math.degrees(math.acos(dot))


def _relation(p: _G, g: _G) -> tuple[float, float]:
    """(gap along p's baseline after p's advance, perpendicular offset), in points."""
    vx, vy = g.ox - p.ox, g.oy - p.oy
    along = vx * p.dx + vy * p.dy
    perp = abs(vx * p.dy - vy * p.dx)
    return along - p.advance(), perp


def _joins(p: _G, g: _G) -> bool:
    em = max(p.size, g.size, 0.1)
    gap, perp = _relation(p, g)
    if perp > 0.4 * em or gap < -0.6 * em:
        return False
    if g.span is p.span:
        return gap <= 40 * em  # glyphs of one text run stay together, even across justified gaps
    same_layer = g.span.ocg_xref == p.span.ocg_xref and g.span.layer_role == p.span.layer_role
    ratio = max(p.size, g.size) / max(min(p.size, g.size), 0.1)
    # similar size, or a tight smaller/larger unit glyph such as "3.8" + "g" or "4" + "%"
    size_ok = ratio <= 1.15 or (ratio <= 1.6 and gap <= 0.5 * em)
    return same_layer and size_ok and gap <= 1.5 * em and _angle(p, g) <= 35


def _line_text(glyphs: list[_G]) -> tuple[str, str]:
    """(text, raw_text). raw_text keeps the explicit glyphs as drawn."""
    raw = "".join(g.c for g in glyphs)
    solid = [g for g in glyphs if not g.is_space]
    if not solid:
        return "", raw
    em = statistics.median(g.size for g in solid)
    # gaps between consecutive visible glyphs, and whether an explicit space glyph sits between them
    gaps: list[tuple[float, bool]] = []
    prev, space_between = None, False
    for g in glyphs:
        if g.is_space:
            space_between = True
            continue
        if prev is not None:
            gaps.append((_relation(prev, g)[0], space_between))
        prev, space_between = g, False

    tokens = raw.split()
    letter_spaced = len(tokens) >= 3 and sum(len(t) == 1 for t in tokens) >= 0.8 * len(tokens)
    has_spaces = any(sp for _, sp in gaps)
    curved = any(_angle(solid[0], g) > 10 for g in solid[1:])
    if letter_spaced:
        # Tracked type with a space glyph after every letter: decide word breaks by gap size alone.
        typical = statistics.median(gap for gap, _ in gaps) if gaps else 0.0
        breaks = [gap > typical * 1.6 + 0.1 * em for gap, _ in gaps]
    elif has_spaces:
        # The producer wrote real space glyphs: trust them. Gap estimates drift on rotated glyphs (curved
        # headings), so only a very wide gap adds a break.
        breaks = [sp or gap > 1.0 * em for gap, sp in gaps]
    elif curved:
        typical = statistics.median(gap for gap, _ in gaps) if gaps else 0.0
        breaks = [gap > max(0.5 * em, typical + 0.4 * em) for gap, _ in gaps]
    else:
        plain = [gap for gap, sp in gaps if not sp]
        typical = statistics.median(plain) if plain else 0.0
        threshold = max(0.25 * em, typical + 0.2 * em)
        breaks = [sp or gap > threshold for gap, sp in gaps]

    out = [solid[0].c]
    for g, brk in zip(solid[1:], breaks, strict=True):
        out.append((" " if brk else "") + g.c)
    return re.sub(r"\s+", " ", "".join(out)).strip(), raw


def build_lines(spans: list[Span]) -> list[TextLine]:
    """Chain glyphs (in draw order) into lines. Copies (duplicate_of) and invisible/off-page spans are skipped."""
    glyphs: list[_G] = []
    for s in sorted(spans, key=lambda s: s.seqno):
        if s.duplicate_of or s.render == "invisible" or s.off_page:
            continue
        for ch in s.chars:
            glyphs.append(_G(ch.c, ch.origin[0], ch.origin[1], ch.bbox, s.dir[0], s.dir[1], s.size, s))

    groups: list[list[_G]] = []
    for g in glyphs:
        cur = groups[-1] if groups else None
        ref = next((x for x in reversed(cur) if not x.is_space), None) if cur else None
        if ref is not None and _joins(ref, g):
            cur.append(g)
        elif g.is_space:
            continue  # a space never starts a line
        else:
            groups.append([g])

    lines: list[TextLine] = []
    for i, grp in enumerate(groups, start=1):
        text, raw = _line_text(grp)
        solid = [g for g in grp if not g.is_space]
        if not text:
            continue
        rect = pymupdf.Rect()
        for g in solid:
            rect.include_rect(g.bbox)
        span_ids = list(dict.fromkeys(g.span.id for g in grp))
        colors = Counter(g.span.color for g in solid)
        dirs = [(g.dx, g.dy) for g in solid]
        curved = any(_angle(solid[0], g) > 10 for g in solid[1:]) if len(dirs) > 1 else False
        first = grp[0].span
        lines.append(
            TextLine(
                id=f"l{i:04d}",
                text=text,
                raw_text=raw,
                span_ids=span_ids,
                bbox=tuple(rect),
                font_size=round(statistics.median(g.size for g in solid), 2),
                color=colors.most_common(1)[0][0],
                is_curved=curved,
                ocg_xref=first.ocg_xref,
                layer_role=first.layer_role,
                seqno_min=min(g.span.seqno for g in grp),
            )
        )
    return lines


# ------------------------------------------------------------------------------------------------ blocks


def _color_close(a: tuple, b: tuple, tol: float = 0.08) -> bool:
    if len(a) != len(b):
        return False
    return all(abs(x - y) <= tol for x, y in zip(a, b, strict=True))


def _expanded(line: TextLine, dx: float, dy: float) -> pymupdf.Rect:
    x0, y0, x1, y1 = line.bbox
    return pymupdf.Rect(x0 - dx, y0 - dy, x1 + dx, y1 + dy)


def _can_merge(a: TextLine, b: TextLine) -> bool:
    if a.layer_role != "artwork" or b.layer_role != "artwork":
        return False  # dieline text: one block per line
    if (a.panel_id, a.ocg_xref, a.visible) != (b.panel_id, b.ocg_xref, b.visible):
        return False
    if not _color_close(a.color, b.color):
        return False
    small, big = sorted((a.font_size, b.font_size))
    if big / max(small, 0.1) > 2.0:
        return False
    ha = a.bbox[3] - a.bbox[1]
    hb = b.bbox[3] - b.bbox[1]
    dy = 0.6 * min(ha, hb)
    dx = 1.0 * small
    return _expanded(a, dx / 2, dy / 2).intersects(_expanded(b, dx / 2, dy / 2))


def _block_text(lines: list[TextLine]) -> str:
    """Rows top-to-bottom (lines whose vertical centres are close form one row), left-to-right inside a row."""
    ordered = sorted(lines, key=lambda ln: ((ln.bbox[1] + ln.bbox[3]) / 2, ln.bbox[0]))
    rows: list[list[TextLine]] = []
    for ln in ordered:
        cy = (ln.bbox[1] + ln.bbox[3]) / 2
        h = ln.bbox[3] - ln.bbox[1]
        if rows:
            last = rows[-1][-1]
            lcy = (last.bbox[1] + last.bbox[3]) / 2
            if abs(cy - lcy) <= 0.5 * min(h, last.bbox[3] - last.bbox[1]):
                rows[-1].append(ln)
                continue
        rows.append([ln])
    return "\n".join(" ".join(x.text for x in sorted(r, key=lambda ln: ln.bbox[0])) for r in rows)


def build_blocks(lines: list[TextLine]) -> list[list[TextLine]]:
    """Group lines into blocks (union-find on proximity). Returns line groups; the caller builds TextBlocks."""
    parent = list(range(len(lines)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i in range(len(lines)):
        for j in range(i + 1, len(lines)):
            if _can_merge(lines[i], lines[j]):
                parent[find(i)] = find(j)
    groups: dict[int, list[TextLine]] = {}
    for i, ln in enumerate(lines):
        groups.setdefault(find(i), []).append(ln)
    return list(groups.values())


def make_block(block_id: str, group: list[TextLine], spans_by_id: dict[str, Span]) -> TextBlock:
    rect = pymupdf.Rect()
    for ln in group:
        rect.include_rect(ln.bbox)
    spans = [spans_by_id[sid] for ln in group for sid in ln.span_ids if sid in spans_by_id]
    sizes = Counter(round(ln.font_size, 1) for ln in group)
    colors = Counter(ln.color for ln in group)
    first = group[0]
    return TextBlock(
        id=block_id,
        text=_block_text(group),
        line_ids=[ln.id for ln in sorted(group, key=lambda ln: (ln.bbox[1], ln.bbox[0]))],
        bbox=tuple(rect),
        panel_id=first.panel_id,
        font_size=sizes.most_common(1)[0][0],
        color=colors.most_common(1)[0][0],
        seqno_min=min(s.seqno for s in spans) if spans else 0,
        seqno_max=max(s.seqno for s in spans) if spans else 0,
        is_curved=any(ln.is_curved for ln in group),
        ocg_xref=first.ocg_xref,
        ocg_name=spans[0].ocg_name if spans else None,
        layer_role=first.layer_role,
        visible=first.visible,
    )


def reading_order_key(block: TextBlock) -> tuple:
    return (round(block.bbox[1] / 6), block.bbox[0])
