"""Render confirmation of text visibility (Phase 1 step B).

Question asked per block: "if this text were not drawn, would the printed page look different?"
If removing it changes no pixel, it is hidden. This is checked by rendering, not by geometry.

How:
1. Which content-stream text object (BT ... ET) drew each span?  One in-memory variant gives every BT block a
   unique fill/stroke colour (block number encoded in R and G). texttrace reports each glyph's colour, so each
   glyph -> block number. Glyphs are matched to the original spans by (type, char, origin, occurrence).
2. For a candidate block: make the BT blocks that drew it invisible (text render mode 3, the block's own
   Tr operators removed, the previous mode restored after ET), re-render its area with the dieline
   layers switched off, and compare glyph boxes pixel by pixel with the unmodified rendering.
   render_visible_fraction = share of glyphs whose box changes.

Candidates (default): blocks the geometric pass did not call visible, plus blocks with later-drawn artwork
text over them (text drawn on top of text, e.g. a stroked / outlined copy of the same words). With
full=True every artwork block is checked.

Everything happens on in-memory copies; the original file is never changed. Any failure leaves the
geometric result in place (render_check = not_checked) with warning RENDER_CHECK_FAILED.
"""

from __future__ import annotations

import io
import time
from collections import defaultdict

import numpy as np
import pikepdf
import pymupdf

from esko_brief.extract import pdf_layers
from esko_brief.model.pack_model import PackModel, RenderCheckRow, Span, TextBlock

ZOOM = 3.0
# A glyph "shows" when removing it changes at least MIN_GLYPH_CHANGE of its box by more than PIXEL_DELTA
# (summed RGB). Lower bars count anti-aliasing noise: an identical glyph drawn twice only brightens its edges.
PIXEL_DELTA = 90
MIN_GLYPH_CHANGE = 0.02
VISIBLE_FROM = 0.95  # share of glyphs that must show for "visible"
COLOR_OPS = {"rg", "RG", "g", "G", "k", "K", "cs", "CS", "sc", "SC", "scn", "SCN"}
TEXT_SHOW = {"Tj", "TJ", "'", '"'}


# ----------------------------------------------------------------------------------- content streams


class _Stream:
    """One content stream (page content or Form XObject) split into operator chunks."""

    def __init__(self, xref: int, data: bytes, owner: pikepdf.Pdf):
        self.xref = xref
        self.original = data
        ops = list(pikepdf.parse_content_stream(pikepdf.Stream(owner, data)))
        self.chunks = [pikepdf.unparse_content_stream([op]) for op in ops]
        self.names = [str(op.operator) for op in ops]
        # text render mode in force *before* each operator (graphics state, saved by q / restored by Q)
        self.tr = [0] * (len(ops) + 1)
        stack, cur = [], 0
        for i, op in enumerate(ops):
            self.tr[i] = cur
            if self.names[i] == "q":
                stack.append(cur)
            elif self.names[i] == "Q":
                cur = stack.pop() if stack else 0
            elif self.names[i] == "Tr":
                cur = int(op.operands[0])
        self.tr[len(ops)] = cur
        self.blocks: list[tuple[int, int]] = []
        start = None
        for i, n in enumerate(self.names):
            if n == "BT":
                start = i
            elif n == "ET" and start is not None:
                self.blocks.append((start, i))
                start = None

    def rebuild(self, invisible: set[int] = frozenset(), colors: dict[int, tuple] | None = None) -> bytes:
        """Stream bytes with the given local blocks made invisible and/or recoloured."""
        out: list[bytes] = []
        block_at = {a: k for k, (a, _) in enumerate(self.blocks)}
        end_of = {b: k for k, (_, b) in enumerate(self.blocks)}
        inside: int | None = None
        for i, chunk in enumerate(self.chunks):
            name = self.names[i]
            if inside is not None:
                if inside in invisible and name == "Tr":
                    continue
                if colors and inside in colors and name in COLOR_OPS:
                    continue
            out.append(chunk)
            if i in block_at:
                inside = block_at[i]
                if inside in invisible:
                    out.append(b"3 Tr")
                if colors and inside in colors:
                    r, g, b = colors[inside]
                    out.append(f"{r:.6f} {g:.6f} {b:.6f} rg {r:.6f} {g:.6f} {b:.6f} RG".encode())
            elif i in end_of:
                if end_of[i] in invisible:
                    out.append(f"{self.tr[i + 1]} Tr".encode())
                inside = None
        return b"\n".join(out)


def _text_streams(doc: pymupdf.Document, page_index: int) -> list[_Stream]:
    """Page content streams plus every (nested) Form XObject that contains text."""
    owner = pikepdf.new()
    page = doc[page_index]
    xrefs = list(page.get_contents())
    pdf = pikepdf.open(io.BytesIO(doc.tobytes()))
    seen: set[int] = set()

    def forms(resources):
        if resources is None:
            return
        for _, xo in (resources.get("/XObject") or {}).items():
            n = xo.objgen[0]
            if not n or n in seen or xo.get("/Subtype") != "/Form":
                continue
            seen.add(n)
            xrefs.append(n)
            forms(xo.get("/Resources"))

    forms(pdf.pages[page_index].obj.get("/Resources"))
    streams = []
    for x in xrefs:
        data = doc.xref_stream(x)
        if data and b"BT" in data:
            streams.append(_Stream(x, data, owner))
    return streams


def _apply(doc, page, streams, invisible: dict[int, set[int]] | None = None, colors=None):
    for si, st in enumerate(streams):
        doc.update_stream(
            st.xref,
            st.rebuild((invisible or {}).get(si, set()), (colors or {}).get(si)),
        )
    return doc.reload_page(page)


def _restore(doc, page, streams):
    for st in streams:
        doc.update_stream(st.xref, st.original)
    return doc.reload_page(page)


# --------------------------------------------------------------------------------------- span -> block


def _glyph_keys(trace: list[dict]):
    """Yield (key, span_index, seqno) for every glyph in draw order; key includes an occurrence counter."""
    seen: dict[tuple, int] = defaultdict(int)
    for idx, s in enumerate(sorted(trace, key=lambda s: s["seqno"])):
        for c in s["chars"]:
            base = (s["type"], c[0], round(c[2][0], 1), round(c[2][1], 1))
            seen[base] += 1
            yield base + (seen[base],), idx, s


def map_spans_to_blocks(doc, page, streams) -> dict[str, set[tuple[int, int]]]:
    """Span id (as built by pdf_text.read_spans) -> {(stream index, local BT block index)}."""
    numbering = {}
    colors: dict[int, dict[int, tuple]] = {}
    n = 0
    for si, st in enumerate(streams):
        colors[si] = {}
        for k in range(len(st.blocks)):
            n += 1
            numbering[n] = (si, k)
            colors[si][k] = ((n // 256) / 255, (n % 256) / 255, 0.2)
    base_trace = page.get_texttrace()
    page = _apply(doc, page, streams, colors=colors)
    tagged = {}
    for key, _, s in _glyph_keys(page.get_texttrace()):
        col = s.get("color") or ()
        if len(col) == 3 and abs(col[2] - 0.2) < 0.01:
            tagged[key] = numbering.get(round(col[0] * 255) * 256 + round(col[1] * 255))
    page = _restore(doc, page, streams)

    # span ids follow pdf_text.read_spans: s{seqno}_{k}, k counting spans that share a seqno
    per_seq: dict[int, int] = defaultdict(int)
    ids = {}
    for s in sorted(base_trace, key=lambda s: s["seqno"]):
        per_seq[s["seqno"]] += 1
        ids[id(s)] = f"s{s['seqno']}_{per_seq[s['seqno']]}"
    out: dict[str, set] = defaultdict(set)
    for key, _, s in _glyph_keys(base_trace):
        blk = tagged.get(key)
        if blk is not None:
            out[ids[id(s)]].add(blk)
    return out


# ------------------------------------------------------------------------------------------ rendering


def _render(page, clip: pymupdf.Rect) -> np.ndarray:
    pix = page.get_pixmap(matrix=pymupdf.Matrix(ZOOM, ZOOM), clip=clip, alpha=False)
    return np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width, 3).astype(np.int16)


def _visible_fraction(before: np.ndarray, after: np.ndarray, clip: pymupdf.Rect, glyph_boxes) -> float:
    if before.shape != after.shape:
        return 1.0
    changed = np.abs(before - after).sum(axis=2) > PIXEL_DELTA
    shown = 0
    for box in glyph_boxes:
        r = pymupdf.IRect((pymupdf.Rect(box) - (clip.x0, clip.y0, clip.x0, clip.y0)) * ZOOM)
        r &= pymupdf.IRect(0, 0, changed.shape[1], changed.shape[0])
        if not r.is_empty and changed[r.y0 : r.y1, r.x0 : r.x1].mean() >= MIN_GLYPH_CHANGE:
            shown += 1
    return shown / len(glyph_boxes) if glyph_boxes else 1.0


# ------------------------------------------------------------------------------------------- candidates


def _intersect_frac(a, b) -> float:
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    area = (a[2] - a[0]) * (a[3] - a[1])
    return (w * h / area) if w > 0 and h > 0 and area > 0 else 0.0


def candidates(model: PackModel, spans: list[Span], full: bool) -> dict[str, str]:
    """block id -> reason for checking it."""
    span_by_id = {s.id: s for s in spans}
    line_spans = {ln.id: ln.span_ids for ln in model.lines}
    art_text = [s for s in spans if s.layer_role == "artwork" and s.text.strip() and not s.off_page]
    out = {}
    for b in model.blocks:
        if b.layer_role != "artwork":
            continue
        if b.visibility != "visible":
            out[b.id] = f"geometry: {b.visibility}"
            continue
        mine = [span_by_id[i] for lid in b.line_ids for i in line_spans[lid] if i in span_by_id]
        for s in mine:
            over = [
                o
                for o in art_text
                if o.seqno > s.seqno and o.id != s.id and _intersect_frac(s.bbox, o.bbox) > 0.5
            ]
            if over:
                kind = "own copy" if any(o.duplicate_of == s.id for o in over) else "other text"
                out[b.id] = f"later text drawn on top ({kind})"
                break
        else:
            if full:
                out[b.id] = "full check"
    return out


# -------------------------------------------------------------------------------------------- main step


def _later_copy(block: TextBlock, model: PackModel, spans: list[Span]) -> bool:
    span_ids = {i for ln in model.lines if ln.id in set(block.line_ids) for i in ln.span_ids}
    return any(s.duplicate_of in span_ids for s in spans)


def render_confirm(model: PackModel, ctx, full: bool = False) -> None:
    """Confirm or correct block visibility by rendering (in place). Never raises."""
    t0 = time.perf_counter()
    try:
        _render_confirm(model, ctx, full)
    except Exception as exc:  # noqa: BLE001 - step B must never break the model
        for b in model.blocks:
            b.render_check = "not_checked"
        model.render_checks = []
        model.warn("RENDER_CHECK_FAILED", f"render confirmation failed, geometric result kept: {exc}")
    model.stats["seconds_render_check"] = round(time.perf_counter() - t0, 3)


def _render_confirm(model: PackModel, ctx, full: bool) -> None:
    page_index = 0
    todo = candidates(model, ctx.spans, full)
    if not todo:
        return
    # mapping uses the full document (all layers on) so glyph order matches the extracted spans;
    # rendering uses the artwork-only view so dieline overlays cannot hide or reveal anything.
    map_doc = pdf_layers.open_with_ocg_states(ctx.raw, ctx.all_xrefs, off=[])
    map_page = map_doc[page_index]
    map_streams = _text_streams(map_doc, page_index)
    span_blocks = map_spans_to_blocks(map_doc, map_page, map_streams)

    art_doc = pdf_layers.open_with_ocg_states(ctx.raw, ctx.all_xrefs, off=ctx.structural_xrefs)
    art_page = art_doc[page_index]
    streams = _text_streams(art_doc, page_index)
    if [s.xref for s in streams] != [s.xref for s in map_streams]:
        raise RuntimeError("content streams differ between the mapping and rendering views")

    span_by_id = {s.id: s for s in ctx.spans}
    line_spans = {ln.id: ln.span_ids for ln in model.lines}
    by_id = {b.id: b for b in model.blocks}
    rows = []
    state = {"page": art_page}

    def check(spans_: list[Span], bbox) -> tuple[float | None, int]:
        """(share of glyphs whose removal changes the rendering, text objects switched off)."""
        targets: dict[int, set[int]] = defaultdict(set)
        for s in spans_:
            for si, k in span_blocks.get(s.id, ()):
                targets[si].add(k)
        glyphs = [g.bbox for s in spans_ for g in s.chars if g.c.strip()]
        clip = (pymupdf.Rect(bbox) + (-1, -1, 1, 1)) & state["page"].rect
        if not targets or not glyphs or clip.is_empty:
            return None, 0
        before = _render(state["page"], clip)
        state["page"] = _apply(art_doc, state["page"], streams, invisible=targets)
        after = _render(state["page"], clip)
        state["page"] = _restore(art_doc, state["page"], streams)
        return round(_visible_fraction(before, after, clip, glyphs), 3), sum(len(v) for v in targets.values())

    for bid, reason in todo.items():
        b = by_id[bid]
        mine = [span_by_id[i] for lid in b.line_ids for i in line_spans[lid] if i in span_by_id]
        frac, n_off = check(mine, b.bbox)
        if frac is None:
            rows.append(
                RenderCheckRow(
                    block_id=bid,
                    text=b.text,
                    reason=reason + "; no text object found",
                    geometric=b.visibility,
                    render_visible_fraction=None,
                    final=b.visibility,
                    render_check="not_checked",
                )
            )
            continue

        geometric = b.visibility
        if frac == 0.0:
            covered_by_copy = _later_copy(b, model, ctx.spans) or "own copy" in reason
            final = (
                "covered_by_outline_copy"
                if (covered_by_copy or geometric == "covered_by_outline_copy")
                else "hidden"
            )
        elif frac < VISIBLE_FROM:
            final = "partially_hidden"
        else:
            final = "visible"
        agrees = final == geometric
        b.render_check = "confirmed" if agrees else "disagrees"
        b.render_visible_fraction = frac
        if not agrees:
            b.geometric_visibility = geometric
            b.visibility = final
            b.visible = final != "hidden"
        rows.append(
            RenderCheckRow(
                block_id=bid,
                text=b.text,
                reason=reason,
                geometric=geometric,
                render_visible_fraction=frac,
                final=final,
                render_check=b.render_check,
                text_blocks_made_invisible=n_off,
            )
        )
        # Identical copies of this text drawn elsewhere in the stream: check each copy on its own.
        # The block stays visible if any copy shows; a copy that never shows is an outline/overprint copy.
        if "own copy" in reason:
            ids = {s.id for s in mine}
            copies: dict[int, list[Span]] = defaultdict(list)  # one check per copy object (draw call)
            for s in ctx.spans:
                if s.duplicate_of in ids and s.text.strip():
                    copies[s.seqno].append(s)
            for seq, group in sorted(copies.items()):
                rect = pymupdf.Rect()
                for s in group:
                    rect.include_rect(s.bbox)
                cfrac, cn = check(group, tuple(rect))
                if cfrac is None:
                    continue
                vis = "covered_by_outline_copy" if cfrac == 0.0 else "visible"
                for s in group:
                    s.visibility, s.render_check = vis, "confirmed"
                rows.append(
                    RenderCheckRow(
                        block_id=f"{bid} copy@{seq}",
                        text="".join(s.text for s in group),
                        reason=f"identical copy ({group[0].render}) of the block's text",
                        geometric="visible",
                        render_visible_fraction=cfrac,
                        final=vis,
                        render_check="confirmed" if vis == "visible" else "disagrees",
                        text_blocks_made_invisible=cn,
                    )
                )
    model.render_checks = rows
    changed = [r.block_id for r in rows if r.render_check == "disagrees"]
    if changed:
        model.warn(
            "RENDER_OVERRIDES_GEOMETRY",
            f"rendering changed the visibility of {len(changed)} blocks (see render_checks)",
            changed,
        )
