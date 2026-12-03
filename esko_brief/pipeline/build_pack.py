"""Build a PackModel from an artwork PDF (Phase 1).

Stages: layers -> spans/lines -> panels -> geometric visibility -> blocks -> graphics -> barcode -> elements.
Each stage is isolated: if one raises, a STAGE_FAILED warning is recorded and later stages continue with
safe fallbacks. The extractor never raises for an unusual PDF; it reports what it could not do.
"""

from __future__ import annotations

import hashlib
import time
import traceback
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

import pymupdf
from shapely.geometry import Point

from esko_brief.extract import barcode as bc
from esko_brief.extract import clips, graphics, panels, pdf_layers, pdf_text, visibility, visibility_render
from esko_brief.model.pack_model import (
    DebugData,
    Drawing,
    Element,
    ImageItem,
    PackModel,
    SourceInfo,
    Span,
    TextBlock,
    TextLine,
)
from esko_brief.spec.spec_reader import find_labeled_value

PAGE = 0


@dataclass
class BuildContext:
    """Objects later steps (render check, debug PNG, exports) need besides the model."""

    raw: bytes
    art_doc: pymupdf.Document | None = None  # document with every non-artwork OCG switched off
    full_doc: pymupdf.Document | None = None  # document with every OCG on
    structural_xrefs: list[int] = field(default_factory=list)
    all_xrefs: list[int] = field(default_factory=list)
    spans: list[Span] = field(default_factory=list)
    timings: dict[str, float] = field(default_factory=dict)


class _Stage:
    def __init__(self, model: PackModel, ctx: BuildContext, name: str):
        self.model, self.ctx, self.name = model, ctx, name

    def __enter__(self):
        self.t0 = time.perf_counter()
        return self

    def __exit__(self, exc_type, exc, tb):
        self.ctx.timings[self.name] = round(time.perf_counter() - self.t0, 3)
        if exc is not None:
            last = traceback.format_exception(exc_type, exc, tb)[-1].strip()
            self.model.warn("STAGE_FAILED", f"stage '{self.name}' failed: {last}")
            return True  # swallow: the pipeline continues with fallbacks
        return False


def _drawing_models(raw_drawings, chains, roles, names) -> list[Drawing]:
    out = []
    for d, chain, role in zip(raw_drawings, chains, roles, strict=True):
        items = d["items"]
        out.append(
            Drawing(
                id=f"d{d['seqno']}",
                seqno=d["seqno"],
                kind=d["type"],
                rect=tuple(round(v, 2) for v in d["rect"]),
                fill=tuple(round(v, 4) for v in d["fill"]) if d.get("fill") else None,
                color=tuple(round(v, 4) for v in d["color"]) if d.get("color") else None,
                fill_opacity=d.get("fill_opacity"),
                n_items=len(items),
                is_rect=len(items) == 1 and items[0][0] == "re",
                ocg_xref=chain[-1] if chain else None,
                ocg_name=names.get(chain[-1]) if chain else None,
                ocg_chain=list(chain),
                layer_role=role,
            )
        )
    return out


def _add_image_clips(model: PackModel, raw: bytes, doc, images: list[ImageItem]) -> None:
    if not images:
        return
    placements = clips.image_placements(pdf_layers.open_pikepdf(raw), doc[PAGE].transformation_matrix, PAGE)
    matched = len(placements) == len(images) and all(
        max(abs(a - b) for a, b in zip(p.bbox, i.bbox, strict=True)) <= 1.5
        for p, i in zip(placements, images, strict=True)
    )
    if not matched:
        model.warn(
            "IMAGE_CLIP_UNKNOWN",
            f"clip paths could not be matched to the {len(images)} placed images; photos are clipped to their panel",
        )
        return
    for p, i in zip(placements, images, strict=True):
        i.clip_bbox = p.clip


def build_pack_model(
    pdf_path: str | Path,
    spec_path: str | Path | None = None,
    render_check: bool = True,
    full_visibility: bool = False,
) -> tuple[PackModel, DebugData, BuildContext]:
    """render_check: run step B (render confirmation) on suspect blocks; full_visibility: on every block."""
    t_start = time.perf_counter()
    pdf_path = Path(pdf_path)
    raw = pdf_path.read_bytes()
    ctx = BuildContext(raw=raw)
    doc = pymupdf.open("pdf", raw)
    page = doc[PAGE]
    model = PackModel(
        source=SourceInfo(
            path=str(pdf_path),
            sha256=hashlib.sha256(raw).hexdigest(),
            page_count=doc.page_count,
            page_width=round(page.rect.width, 2),
            page_height=round(page.rect.height, 2),
            creator=doc.metadata.get("creator") or "",
            producer=doc.metadata.get("producer") or "",
        )
    )
    debug = DebugData()
    if doc.page_count > 1:
        model.warn("MULTI_PAGE", f"{doc.page_count} pages; only page 1 is analysed")

    # ------------------------------------------------------------------ 1. layers
    ocgs: list[dict] = []
    roles: dict[int, tuple[str, str]] = {}
    names: dict[int, str] = {}
    attr = None
    with _Stage(model, ctx, "layers"):
        pdf = pdf_layers.open_pikepdf(raw)
        ocgs = pdf_layers.list_ocgs(doc, pdf)
        walk = pdf_layers.walk_oc_sections(pdf, PAGE)
        extra = pdf_layers.undeclared_ocgs(ocgs, walk)
        if extra:
            model.warn(
                "OCG_NOT_DECLARED",
                f"{len(extra)} OCGs are used by content but missing from /OCProperties; declared in memory to "
                f"attribute their content",
                [f"ocg:{o['xref']}" for o in extra],
            )
            raw = pdf_layers.declare_ocgs(raw, [o["xref"] for o in extra])
            ctx.raw = raw
            ocgs = ocgs + extra
        names = {o["xref"]: o["name"] for o in ocgs}
        ctx.all_xrefs = [o["xref"] for o in ocgs]
        attr = pdf_layers.attribute_items(raw, walk, ctx.all_xrefs, PAGE)
        roles = pdf_layers.resolve_ocg_roles(ocgs, walk, pdf_layers.RoleResolver.from_rules())
        model.ocgs = pdf_layers.build_ocg_infos(ocgs, roles, walk, attr, model)
    if not ocgs:
        model.warn("NO_LAYERS", "the PDF has no optional content groups; all content is treated as artwork")
    if attr is None:  # fallback: plain extraction, no layer information
        base = pymupdf.open("pdf", raw)
        items = pdf_layers.extract_items(base[PAGE])
        attr = pdf_layers.Attribution(
            base_doc=base,
            items=items,
            span_chains=[[] for _ in items.spans],
            drawing_chains=[[] for _ in items.drawings],
            image_chains=[[] for _ in items.images],
        )
    ctx.full_doc = attr.base_doc
    ctx.structural_xrefs = [x for x, (role, _) in roles.items() if role != "artwork"]
    try:
        ctx.art_doc = pdf_layers.open_with_ocg_states(raw, ctx.all_xrefs, off=ctx.structural_xrefs)
    except Exception as exc:  # noqa: BLE001 - degrade to the full document
        model.warn("STAGE_FAILED", f"could not open artwork-only view: {exc}")
        ctx.art_doc = attr.base_doc

    span_roles = [pdf_layers.item_role(c, roles) for c in attr.span_chains]
    draw_roles = [pdf_layers.item_role(c, roles) for c in attr.drawing_chains]
    img_roles = [pdf_layers.item_role(c, roles) for c in attr.image_chains]
    drawings = _drawing_models(attr.items.drawings, attr.drawing_chains, draw_roles, names)
    raw_by_id = {dm.id: d for dm, d in zip(drawings, attr.items.drawings, strict=True)}
    images = [
        ImageItem(
            id=f"i{seq}",
            seqno=seq,
            bbox=tuple(round(v, 2) for v in entry[1]),
            ocg_xref=chain[-1] if chain else None,
            ocg_name=names.get(chain[-1]) if chain else None,
            ocg_chain=list(chain),
            layer_role=role,
        )
        for (seq, entry), chain, role in zip(attr.items.images, attr.image_chains, img_roles, strict=True)
    ]
    with _Stage(model, ctx, "clips"):
        _add_image_clips(model, raw, doc, images)
    model.images = images
    debug.drawings = drawings

    # ------------------------------------------------------------------ 2. spans and lines
    spans: list[Span] = []
    lines: list[TextLine] = []
    with _Stage(model, ctx, "text"):
        spans = pdf_text.read_spans(attr.items.spans, attr.span_chains, span_roles, names, page.rect)
        spans = pdf_text.dedupe_spans(spans)
        lines = pdf_text.build_lines(spans)
    off = [s.id for s in spans if s.off_page]
    if off:
        model.warn("OFF_PAGE_CONTENT", f"{len(off)} text spans lie outside the page and are ignored", off)
    if not any(s.layer_role == "artwork" and s.text.strip() for s in spans):
        model.warn(
            "NO_TEXT_LAYER_NEEDS_OCR",
            "no artwork text layer found (text may be outlined or rasterized); OCR is not implemented yet",
        )

    # ------------------------------------------------------------------ 3. panels
    index = None
    with _Stage(model, ctx, "panels"):
        cut_crease = [
            d for d, r in zip(attr.items.drawings, draw_roles, strict=True) if r in ("cut", "crease")
        ]
        creases = [d for d, r in zip(attr.items.drawings, draw_roles, strict=True) if r == "crease"]
        labels = panels.collect_labels(lines)
        faces = panels.build_faces(panels.dieline_segments(cut_crease))
        faces, waste = panels.crease_connected(
            faces, panels.dieline_segments(creases), [lb.point for lb in labels]
        )
        if waste:
            model.warn(
                "DIELINE_WASTE", f"{len(waste)} enclosed faces are not crease-connected; treated as waste"
            )
        glue_pts = [
            Point((d["rect"].x0 + d["rect"].x1) / 2, (d["rect"].y0 + d["rect"].y1) / 2)
            for d, r in zip(attr.items.drawings, draw_roles, strict=True)
            if r == "glue"
        ]
        if faces:
            model.panels = panels.name_panels(faces, labels, glue_pts, model.warn)
    if not model.panels:
        model.warn(
            "NO_DIELINE", "no closed cut/crease geometry found; the whole page is treated as one panel"
        )
        model.panels = [panels.whole_page_panel(page.rect.width, page.rect.height)]
    index = panels.PanelIndex(model.panels)
    for s in spans:
        s.panel_id, _ = index.assign(s.bbox)
    for ln in lines:
        ln.panel_id, _ = index.assign(ln.bbox)

    # ------------------------------------------------------------------ 4. geometric visibility
    with _Stage(model, ctx, "visibility"):
        visibility.geometric_visibility(spans, drawings, images, raw_by_id)
    span_by_id = {s.id: s for s in spans}
    for ln in lines:
        ln.visible = visibility.aggregate([span_by_id[i].visibility for i in ln.span_ids]) != "hidden"

    # ------------------------------------------------------------------ 5. blocks
    blocks: list[TextBlock] = []
    with _Stage(model, ctx, "blocks"):
        panel_order = {p.id: i for i, p in enumerate(model.panels)}
        groups = pdf_text.build_blocks(lines)
        provisional = [pdf_text.make_block("tmp", g, span_by_id) for g in groups]
        provisional.sort(
            key=lambda b: (
                b.layer_role != "artwork",
                panel_order.get(b.panel_id, 99),
                pdf_text.reading_order_key(b),
            )
        )
        line_by_id = {ln.id: ln for ln in lines}
        for n, b in enumerate(provisional, start=1):
            b.id = f"b{n:03d}"
            bspans = [span_by_id[sid] for lid in b.line_ids for sid in line_by_id[lid].span_ids]
            b.visibility = visibility.aggregate([s.visibility for s in bspans])
            b.visible = b.visibility != "hidden"
            b.coverage = round(max((s.coverage for s in bspans), default=0.0), 3)
            b.occluded_by = sorted({o for s in bspans for o in s.occluded_by})[:10]
            b.panel_id, b.panel_overlap = index.assign(b.bbox)
            if b.layer_role != "artwork":
                b.dieline_kind, _ = panels.classify_dieline_text(b.text)
            blocks.append(b)
    model.blocks = blocks
    model.lines = lines
    art = [b for b in blocks if b.layer_role == "artwork"]
    for b in art:
        if b.panel_id is None:
            model.warn("OUTSIDE_PANELS", f"block {b.id} lies outside every panel", [b.id])
        elif b.panel_overlap and b.panel_overlap[0][1] < 0.9:
            parts = ", ".join(f"{pid} {frac:.0%}" for pid, frac in b.panel_overlap)
            model.warn("SPAN_SPANS_PANELS", f"block {b.id} crosses panel boundaries ({parts})", [b.id])

    # ------------------------------------------------------------------ 5b. render confirmation (step B)
    ctx.spans = spans
    if render_check and model.blocks:
        visibility_render.render_confirm(model, ctx, full=full_visibility)
    _visibility_warnings(model, art)

    # ------------------------------------------------------------------ 6. graphics
    with _Stage(model, ctx, "graphics"):
        model.graphics, skipped = graphics.graphic_regions(drawings, images, model.panels, index, blocks)
        model.stats["background_fills_skipped"] = skipped

    # ------------------------------------------------------------------ 7. barcode
    with _Stage(model, ctx, "barcode"):
        region = None
        bc_items = [d.rect for d in drawings if d.layer_role == "barcode_area"] + [
            im.bbox for im in images if im.layer_role == "barcode_area"
        ]
        if bc_items:
            r = pymupdf.Rect()
            for it in bc_items:
                r.include_rect(it)
            region = tuple(r)
        spec_upc = None
        if spec_path is not None:
            try:
                spec_upc = find_labeled_value(spec_path, r"\bUPC\b|\bbarcode\b|\bGTIN\b|\bEAN\b")
            except Exception as exc:  # noqa: BLE001
                model.warn("SPEC_READ_FAILED", f"could not read the content sheet: {exc}")
        model.barcode = bc.analyze_barcode(ctx.art_doc[PAGE], region, spans, spec_upc, model.warn)

    # ------------------------------------------------------------------ 8. elements (CLAUDE.md contract)
    model.elements = [
        Element(
            id=b.id,
            kind="dieline_label" if b.layer_role != "artwork" else "unclassified",
            text=b.text,
            panel=b.panel_id,
            bbox=b.bbox,
            layer=b.ocg_name,
            ocg_xref=b.ocg_xref,
            visible=b.visible,
            font_size=b.font_size,
        )
        for b in blocks
    ]

    debug.spans = spans
    ctx.spans = spans
    model.stats.update(
        {
            "spans_raw": len(attr.items.spans),
            "spans_kept": sum(1 for s in spans if not s.duplicate_of),
            "span_copies": sum(1 for s in spans if s.duplicate_of),
            "lines": len(lines),
            "blocks": len(blocks),
            "artwork_blocks": len(art),
            "drawings": len(drawings),
            "images": len(images),
            "panels": len(model.panels),
            "graphics": len(model.graphics),
            "warnings": len(model.warnings),
            "seconds_total": round(time.perf_counter() - t_start, 2),
        }
    )
    for k, v in ctx.timings.items():
        model.stats[f"seconds_{k}"] = v
    codes = Counter(w.code for w in model.warnings)
    model.stats["warning_codes"] = ", ".join(f"{c}={n}" for c, n in sorted(codes.items()))
    return model, debug, ctx


def _visibility_warnings(model: PackModel, art: list[TextBlock]) -> None:
    hidden = [b.id for b in art if b.visibility == "hidden"]
    if hidden:
        model.warn("HIDDEN_TEXT", f"{len(hidden)} text blocks are covered by artwork drawn later", hidden)
    partial = [b.id for b in art if b.visibility == "partially_hidden"]
    if partial:
        model.warn("PARTIALLY_HIDDEN_TEXT", f"{len(partial)} text blocks are partly covered", partial)
    outline = [b.id for b in art if b.visibility == "covered_by_outline_copy"]
    if outline:
        model.warn(
            "OUTLINE_COPY",
            f"{len(outline)} live-text blocks are covered by an outlined copy of themselves (content visible)",
            outline,
        )
    curved = [b.id for b in art if b.is_curved]
    if curved:
        model.warn(
            "CURVED_TEXT",
            "text set along a curve was reassembled from single glyphs; verify spelling",
            curved,
        )
