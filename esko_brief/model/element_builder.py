"""PackModel (+ content sheet) -> ClassifiedPack of LogicalElements.

Order of work:
  1. composites first, consuming their blocks/graphics:
       nutrition tables (one per visibility state inside a "Nutrition Facts" region; hidden tables stay separate),
       nutrition strips (rows of small shapes each holding "label amount unit %"), the barcode;
  2. badge / pill shapes are attached to the one text block they carry;
  3. every remaining artwork text block becomes an element; blocks with the same text on the same panel that
     overlap are merged, and every identical draw (fill+stroke twin, outlined copy, overprint) is listed in
     `copies` - one element, never two;
  4. remaining graphics -> photo (images), decorative (rules / tiny shapes), or mark (UNIDENTIFIED: rules
     cannot name a logo or seal; Phase 2 step B asks the vision model, as AI_SUGGESTED);
  5. dieline text -> dieline_label.
Text elements are classified by element_classifier (patterns first, content sheet confirms).
"""

from __future__ import annotations

import re
import statistics
from collections import defaultdict

import pymupdf

from esko_brief.model.element_classifier import TextFeatures, classify_text
from esko_brief.model.elements import ClassifiedPack, Copy, LogicalElement, NutritionTable
from esko_brief.model.pack_model import DebugData, GraphicRegion, PackModel, TextBlock, TextLine
from esko_brief.model.parsers.allergens import parse_allergens
from esko_brief.model.parsers.ingredients import parse_ingredients
from esko_brief.model.parsers.net_qty import parse_quantities
from esko_brief.model.parsers.nutrition import parse_nutrition, parse_strip_item
from esko_brief.pdf_util import area, center, iou, union_bbox
from esko_brief.spec.spec_reader import SpecModel
from esko_brief.text_norm import normalize

NUTRITION_TITLE = re.compile(r"^nutrition (facts|information)$", re.I)
BADGE_MAX_AREA_RATIO = 8.0
STRIP_MAX_SIZE = 100.0
DECORATIVE_MAX_THICKNESS = 2.0
DECORATIVE_MAX_AREA = 30.0
MARK_JOIN_GAP = 5.0


class _Ctx:
    def __init__(self, model: PackModel, debug: DebugData, spec: SpecModel | None):
        self.model, self.debug, self.spec = model, debug, spec
        self.blocks = {b.id: b for b in model.blocks}
        self.lines = {ln.id: ln for ln in model.lines}
        self.spans = {s.id: s for s in debug.spans}
        self.copies_of: dict[str, list] = defaultdict(list)
        for s in debug.spans:
            if s.duplicate_of:
                self.copies_of[s.duplicate_of].append(s)
        self.used_blocks: set[str] = set()
        self.used_graphics: set[str] = set()
        self.panel_names = {p.id: p.name for p in model.panels}
        self.panel_order = {p.id: i for i, p in enumerate(model.panels)}
        self.out = ClassifiedPack(pack_sha256=model.source.sha256, elements=[])

    def art_blocks(self) -> list[TextBlock]:
        return [b for b in self.model.blocks if b.layer_role == "artwork" and b.id not in self.used_blocks]

    def block_lines(self, block_ids) -> list[TextLine]:
        return [self.lines[lid] for bid in block_ids for lid in self.blocks[bid].line_ids]

    def copies(self, block_ids: list[str]) -> list[Copy]:
        primary = [
            self.spans[sid] for ln in self.block_lines(block_ids) for sid in ln.span_ids if sid in self.spans
        ]
        by_seq: dict[int, list] = defaultdict(list)
        for s in primary:
            by_seq[s.seqno].append(s)
        out = [
            Copy(
                seqno=seq,
                role="primary",
                render=ss[0].render,
                visibility=ss[0].visibility,
                span_ids=[s.id for s in ss],
            )
            for seq, ss in sorted(by_seq.items())
        ]
        dup_by_seq: dict[int, list] = defaultdict(list)
        for s in primary:
            for c in self.copies_of.get(s.id, []):
                dup_by_seq[c.seqno].append(c)
        out += [
            Copy(
                seqno=seq,
                role="copy",
                render=ss[0].render,
                visibility=ss[0].visibility,
                span_ids=[s.id for s in ss],
            )
            for seq, ss in sorted(dup_by_seq.items())
        ]
        return out

    def element(
        self, kind, confidence, rule_id, reason, text, bbox, block_ids=(), graphic_ids=(), **kw
    ) -> LogicalElement:
        blocks = [self.blocks[b] for b in block_ids]
        panel_id = kw.pop("panel_id", None) or (blocks[0].panel_id if blocks else None)
        visible = kw.pop("visible", all(b.visible for b in blocks) if blocks else True)
        vis = kw.pop("visibility", _agg_visibility([b.visibility for b in blocks]) if blocks else "visible")
        background = kw.pop("background", None)
        shapes = kw.pop("shapes", [background] if background else [])
        el = LogicalElement(
            id="tmp",
            kind=kind,
            confidence=confidence,
            rule_id=rule_id,
            reason=reason,
            text=text,
            panel_id=panel_id,
            panel_name=self.panel_names.get(panel_id),
            bbox=tuple(round(v, 2) for v in bbox),
            union_bbox=tuple(round(v, 2) for v in union_bbox([bbox, *(s.bbox for s in shapes)])),
            background_graphic_id=background.id if background else None,
            ocg_xref=blocks[0].ocg_xref if blocks else None,
            ocg_name=blocks[0].ocg_name if blocks else None,
            visible=visible,
            visibility=vis,
            block_ids=list(block_ids),
            line_ids=[lid for b in blocks for lid in b.line_ids],
            graphic_ids=list(graphic_ids),
            copies=self.copies(list(block_ids)) if blocks else [],
            font_size=statistics.median([b.font_size for b in blocks]) if blocks else None,
            **kw,
        )
        self.used_blocks.update(block_ids)
        self.used_graphics.update(graphic_ids)
        self.out.elements.append(el)
        return el


def _agg_visibility(values: list[str]) -> str:
    if not values:
        return "visible"
    if all(v == "hidden" for v in values):
        return "hidden"
    if any(v in ("hidden", "partially_hidden") for v in values):
        return "partially_hidden"
    if all(v == "covered_by_outline_copy" for v in values):
        return "covered_by_outline_copy"
    return "visible"


# ------------------------------------------------------------------------------------------- composites


def _nutrition_tables(cx: _Ctx) -> None:
    titles = [b for b in cx.art_blocks() if NUTRITION_TITLE.match(normalize(b.text.split("\n")[0]))]
    seen_line_sets: set[frozenset] = set()
    for t in titles:
        frame = _enclosing_graphic(cx, t)
        if frame is not None:
            region = pymupdf.Rect(frame.bbox)
        else:  # no frame: from the title down to the bottom of its panel, title width + 20%
            p = cx.model.panel(t.panel_id)
            w = t.bbox[2] - t.bbox[0]
            region = pymupdf.Rect(
                t.bbox[0] - 0.2 * w, t.bbox[1], t.bbox[2] + 0.2 * w, p.bbox[3] if p else t.bbox[3] + 400
            )
        lines = [
            ln
            for ln in cx.model.lines
            if ln.layer_role == "artwork"
            and ln.visible == t.visible
            and region.contains(pymupdf.Point(center(ln.bbox)))
        ]
        key = frozenset(ln.id for ln in lines)
        if not lines or key in seen_line_sets:
            continue
        table, warns = parse_nutrition(lines, hidden=not t.visible)
        if len(table.rows) < 3:
            cx.out.warn(
                "NUTRITION_TABLE_TOO_SMALL",
                f"'{t.text[:30]}' region parsed only {len(table.rows)} rows",
                [t.id],
            )
            continue
        seen_line_sets.add(key)
        line_ids = {ln.id for ln in lines}
        block_ids = [b.id for b in cx.art_blocks() if b.visible == t.visible and set(b.line_ids) & line_ids]
        kind = "nutrition_table_eu" if table.format == "eu" else "nutrition_panel_us"
        if table.format == "unknown":
            cx.out.warn(
                "NUTRITION_FORMAT_UNKNOWN", f"nutrition table at {t.id} has no US or EU markers", [t.id]
            )
        graphic_ids = [frame.id] if frame is not None and t.visible else []
        el = cx.element(
            kind,
            "RULE",
            f"nutrition.title+rows ({table.format})",
            f"title '{t.text.split(chr(10))[0]}' with {len(table.rows)} nutrient rows parsed from line positions",
            "\n".join(ln.text for row in _rows(lines) for ln in row),
            union_bbox([ln.bbox for ln in lines]),
            block_ids,
            graphic_ids,
            nutrition=table,
            background=frame if graphic_ids else None,
        )
        for w in warns:
            code, _, msg = w.partition(":")
            cx.out.warn(code, f"{el.kind} ({t.id}): {msg.strip()}", [t.id])


def _rows(lines):
    from esko_brief.model.parsers.nutrition import group_rows

    return group_rows(lines)


def _enclosing_graphic(cx: _Ctx, block: TextBlock) -> GraphicRegion | None:
    """Smallest unused graphic region (not a photo) that contains the block's centre and >= 3 blocks."""
    pt = pymupdf.Point(center(block.bbox))
    cands = [
        g
        for g in cx.model.graphics
        if not g.image_ids and pymupdf.Rect(g.bbox).contains(pt) and len(g.block_ids_inside) >= 3
    ]
    return min(cands, key=lambda g: area(g.bbox)) if cands else None


def _nutrition_strips(cx: _Ctx) -> None:
    items = []
    for g in cx.model.graphics:
        if g.id in cx.used_graphics or g.image_ids or not g.block_ids_inside:
            continue
        w, h = g.bbox[2] - g.bbox[0], g.bbox[3] - g.bbox[1]
        bids = [b for b in g.block_ids_inside if b not in cx.used_blocks]
        if not bids or w > STRIP_MAX_SIZE or h > STRIP_MAX_SIZE:
            continue
        ordered = sorted(bids, key=lambda b: cx.blocks[b].bbox[0])
        text = " ".join(cx.blocks[b].text for b in ordered)
        rows = parse_strip_item(text)
        if rows:
            items.append((g, ordered, rows))
    groups: list[list] = []
    for it in sorted(items, key=lambda it: (it[0].panel_id or "", it[0].bbox[1], it[0].bbox[0])):
        for grp in groups:
            g0 = grp[0][0]
            same_col = abs(g0.bbox[0] - it[0].bbox[0]) <= 5
            same_row = abs(center(g0.bbox)[1] - center(it[0].bbox)[1]) <= 5
            if g0.panel_id == it[0].panel_id and (same_col or same_row):
                grp.append(it)
                break
        else:
            groups.append([it])
    for grp in groups:
        if len(grp) < 2:
            continue
        rows = [r for _, _, rs in grp for r in rs]
        block_ids = [b for _, bids, _ in grp for b in bids]
        for g, bids, rs in grp:
            ids = [lid for b in bids for lid in cx.blocks[b].line_ids]
            for r in rs:
                r.line_ids, r.bbox = ids, g.bbox
        table = NutritionTable(format="eu_strip", rows=rows, hidden=False)
        el = cx.element(
            "nutrition_strip_eu",
            "RULE",
            "nutrition.strip",
            f"{len(grp)} aligned shapes, each holding 'label amount unit %'",
            "\n".join(" ".join(cx.blocks[b].text.split()) for b in block_ids),
            union_bbox([cx.blocks[b].bbox for b in block_ids]),
            block_ids,
            [g.id for g, _, _ in grp],
            nutrition=table,
            shapes=[g for g, _, _ in grp],
        )
        cx.out.warn(
            "NUTRITION_STRIP_BASIS_UNKNOWN",
            f"{len(grp)}-item nutrition strip states no basis (per serving / per 100 g)",
            [el.block_ids[0]],
        )


def _barcode(cx: _Ctx) -> None:
    bc = cx.model.barcode
    if not bc.found or bc.region is None:
        return
    hits = [g for g in cx.model.graphics if g.id not in cx.used_graphics and iou(g.bbox, bc.region) > 0.2]
    text = f"UPC-A {bc.upc_a}" if bc.upc_a else (bc.raw_text or "barcode (not decoded)")
    cx.element(
        "barcode",
        "RULE",
        "barcode.region",
        f"barcode region from {bc.region_source}; decoded {bc.symbology or 'nothing'}",
        text,
        bc.region,
        (),
        [g.id for g in hits],
        panel_id=hits[0].panel_id if hits else None,
    )


def _badges(cx: _Ctx) -> dict[str, tuple[GraphicRegion, bool]]:
    """block id -> (shape behind it, is_compact_badge)."""
    out = {}
    for g in cx.model.graphics:
        if g.id in cx.used_graphics or g.image_ids:
            continue
        bids = [b for b in g.block_ids_inside if b not in cx.used_blocks]
        if len(g.block_ids_inside) != 1 or len(bids) != 1:
            continue
        b = cx.blocks[bids[0]]
        if area(g.bbox) > BADGE_MAX_AREA_RATIO * max(area(b.bbox), 1.0):
            continue
        w, h = g.bbox[2] - g.bbox[0], g.bbox[3] - g.bbox[1]
        compact = 0.6 <= (w / h if h else 99) <= 1.6
        out[b.id] = (g, compact)
    return out


# ----------------------------------------------------------------------------------------- text elements


def _text_elements(cx: _Ctx, badges) -> None:
    blocks = cx.art_blocks()
    groups: list[list[TextBlock]] = []
    for b in blocks:
        for grp in groups:
            r = grp[0]
            if (
                r.panel_id == b.panel_id
                and normalize(r.text) == normalize(b.text)
                and iou(r.bbox, b.bbox) >= 0.5
            ):
                grp.append(b)
                break
        else:
            groups.append([b])

    median_font: dict[str | None, float] = {}
    by_panel = defaultdict(list)
    for grp in groups:
        by_panel[grp[0].panel_id].append(grp[0].font_size)
    for pid, sizes in by_panel.items():
        median_font[pid] = statistics.median(sizes)

    for grp in groups:
        lead = grp[0]
        badge = badges.get(lead.id)
        feats = TextFeatures(
            text=lead.text,
            font_ratio=lead.font_size / max(median_font.get(lead.panel_id, lead.font_size), 0.1),
            inside_badge=bool(badge and badge[1]),
        )
        d = classify_text(feats, cx.spec)
        if d.conflict:
            cx.out.warn("SPEC_KIND_CONFLICT", d.conflict, [lead.id])
        bbox = union_bbox([b.bbox for b in grp])
        el = cx.element(
            d.kind or "unclassified",
            "RULE" if d.kind else "UNCLASSIFIED",
            d.rule_id,
            d.reason,
            lead.text,
            bbox,
            [b.id for b in grp],
            [badge[0].id] if badge else [],
            spec_key=d.spec_key,
            background=badge[0] if badge else None,
        )
        if len(grp) > 1:
            el.reason += f"; {len(grp)} identical blocks merged"
        _parse_contents(cx, el)


def _parse_contents(cx: _Ctx, el: LogicalElement) -> None:
    if el.kind == "ingredients":
        el.ingredients = parse_ingredients(el.text)
        for w in el.ingredients.warnings:
            cx.out.warn(w.split(":")[0], f"{el.block_ids[0]}: {w.split(':', 1)[1].strip()}", el.block_ids)
    elif el.kind == "allergen":
        el.allergens = parse_allergens(el.text)
    elif el.kind == "net_qty":
        el.quantities = parse_quantities(el.text)


# ---------------------------------------------------------------------------------------------- graphics


def _side_by_side(a: GraphicRegion, b: GraphicRegion) -> bool:
    """Same panel, vertically overlapping, separated horizontally by a few points."""
    if a.panel_id != b.panel_id:
        return False
    overlap = min(a.bbox[3], b.bbox[3]) - max(a.bbox[1], b.bbox[1])
    gap = max(a.bbox[0], b.bbox[0]) - min(a.bbox[2], b.bbox[2])
    return overlap > 0.5 * min(a.bbox[3] - a.bbox[1], b.bbox[3] - b.bbox[1]) and gap <= MARK_JOIN_GAP


def _graphics(cx: _Ctx) -> None:
    photos: list[list[GraphicRegion]] = []
    marks: list[list[GraphicRegion]] = []
    for g in cx.model.graphics:
        if g.id in cx.used_graphics:
            continue
        if g.image_ids:
            for grp in photos:
                if iou(grp[0].bbox, g.bbox) > 0.95:
                    grp.append(g)
                    break
            else:
                photos.append([g])
            continue
        w, h = g.bbox[2] - g.bbox[0], g.bbox[3] - g.bbox[1]
        if min(w, h) <= DECORATIVE_MAX_THICKNESS or w * h <= DECORATIVE_MAX_AREA:
            cx.element(
                "decorative",
                "RULE",
                "graphic.thin_or_tiny",
                f"{w:.0f}x{h:.0f} pt shape",
                "",
                g.bbox,
                (),
                [g.id],
                panel_id=g.panel_id,
            )
            continue
        for grp in marks:
            if any(_side_by_side(m, g) for m in grp):
                grp.append(g)
                break
        else:
            marks.append([g])
    for grp in marks:
        cx.element(
            "mark",
            "UNCLASSIFIED",
            None,
            "vector graphic without live text; UNIDENTIFIED until the vision step",
            "",
            union_bbox([g.bbox for g in grp]),
            (),
            [g.id for g in grp],
            panel_id=grp[0].panel_id,
        )
    for grp in photos:
        g = grp[0]
        el = cx.element(
            "photo",
            "RULE",
            "graphic.image",
            "placed image",
            "",
            g.bbox,
            (),
            [x.id for x in grp],
            panel_id=g.panel_id,
        )
        if g.panel_overlap:
            el.reason += "; image box spans " + ", ".join(
                f"{cx.panel_names.get(p, p)} {f:.0%}" for p, f in g.panel_overlap
            )
        if len(grp) > 1:
            el.reason += f"; placed {len(grp)} times at the same position"


def _dieline(cx: _Ctx) -> None:
    for b in cx.model.blocks:
        if b.layer_role != "artwork" and b.id not in cx.used_blocks:
            cx.element(
                "dieline_label",
                "RULE",
                "layer.structural",
                f"on structural layer {b.ocg_name} ({b.dieline_kind or 'text'})",
                b.text,
                b.bbox,
                [b.id],
            )


# -------------------------------------------------------------------------------------------------- main


def build_elements(model: PackModel, debug: DebugData, spec: SpecModel | None = None) -> ClassifiedPack:
    cx = _Ctx(model, debug, spec)
    _nutrition_tables(cx)
    _nutrition_strips(cx)
    _barcode(cx)
    badges = _badges(cx)
    _text_elements(cx, badges)
    _graphics(cx)
    _dieline(cx)

    def order(e: LogicalElement):
        return (
            e.kind == "dieline_label",
            cx.panel_order.get(e.panel_id, 99),
            round(e.bbox[1] / 6),
            e.bbox[0],
        )

    cx.out.elements.sort(key=order)
    rename = {}
    for n, e in enumerate(cx.out.elements, start=1):
        rename[e.id] = f"e{n:03d}"
        e.id = f"e{n:03d}"
    leftover = [b.id for b in model.blocks if b.id not in cx.used_blocks]
    if leftover:
        cx.out.warn("BLOCK_NOT_IN_ELEMENT", f"{len(leftover)} blocks belong to no element", leftover)
    unclassified = [e.id for e in cx.out.elements if e.confidence == "UNCLASSIFIED"]
    if unclassified:
        cx.out.warn(
            "UNCLASSIFIED_ELEMENTS",
            f"{len(unclassified)} elements need the LLM step (text) or vision step (marks)",
            unclassified,
        )
    cx.out.stats.update(
        {
            "elements": len(cx.out.elements),
            "rule": sum(e.confidence == "RULE" for e in cx.out.elements),
            "unclassified": len(unclassified),
        }
    )
    return cx.out
