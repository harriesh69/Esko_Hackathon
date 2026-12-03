"""Human-readable summary and debug PNG for a PackModel."""

from __future__ import annotations

from collections import defaultdict

import pymupdf
from PIL import Image, ImageDraw, ImageFont
from shapely.geometry import Polygon

from esko_brief.model.pack_model import PackModel

VIS_COLORS = {
    "visible": (0, 150, 60),
    "partially_hidden": (240, 140, 0),
    "hidden": (220, 0, 0),
    "covered_by_outline_copy": (150, 60, 200),
}
STRUCTURAL_COLOR = (120, 120, 120)
PANEL_COLOR = (0, 90, 220)
GRAPHIC_COLOR = (0, 170, 200)
BARCODE_COLOR = (220, 0, 170)


def _one_line(text: str, n: int = 60) -> str:
    flat = " / ".join(part.strip() for part in text.splitlines() if part.strip())
    return flat if len(flat) <= n else flat[: n - 1] + "…"


def summary_text(model: PackModel) -> str:
    out: list[str] = []
    s = model.source
    out.append(f"== Artwork: {s.path}  ({s.page_width:.0f} x {s.page_height:.0f} pt, {s.page_count} page(s))")
    out.append(f"   creator: {s.creator} | producer: {s.producer} | sha256 {s.sha256[:12]}…")

    # layers
    names = {o.name for o in model.ocgs}
    out.append(f"\n== Layers: {len(model.ocgs)} OCGs, {len(names)} distinct names (attributed by xref)")
    out.append(
        f"   {'xref':>4}  {'name':28s} {'UI':3s} {'role':12s} | walk: {'paint':>5} {'text':>4} {'img':>3}"
        f" | items: {'draw':>4} {'span':>4} {'img':>3} | ok"
    )
    empty, groups = [], []
    for o in sorted(model.ocgs, key=lambda o: (o.name.lower(), o.xref)):
        if not (o.walk_paint_ops or o.walk_text_ops or o.walk_image_ops or o.drawings or o.spans or o.images):
            (groups if o.nested_items else empty).append(o)
            continue
        out.append(
            f"   {o.xref:>4}  {o.name[:28]:28s} {'yes' if o.in_ui_order else 'NO':3s} {o.role:12s} |"
            f"       {o.walk_paint_ops:>5} {o.walk_text_ops:>4} {o.walk_image_ops:>3} |"
            f"        {o.drawings:>4} {o.spans:>4} {o.images:>3} | {'✓' if o.attribution_ok else '✗'}"
        )
    for o in groups:
        out.append(
            f"   {o.xref:>4}  {o.name[:28]:28s} {'yes' if o.in_ui_order else 'NO':3s} {o.role:12s} |"
            f" parent group only: contains {o.nested_items} items of nested OCGs"
        )
    if empty:
        listed = ", ".join(f"{o.xref} '{o.name}'" for o in sorted(empty, key=lambda o: o.xref))
        out.append(f"   {len(empty)} OCGs carry no content at all: {listed}")

    # panels
    out.append(f"\n== Panels ({len(model.panels)})")
    for p in model.panels:
        lab = f"  labels: {p.dieline_labels}" if p.dieline_labels else ""
        bb = ", ".join(f"{v:.0f}" for v in p.bbox)
        out.append(f"   {p.id} {p.name:46s} {p.role:6s} {'PDP' if p.is_pdp else '   '} [{bb}]{lab}")

    # text by panel
    by_panel: dict[str | None, list] = defaultdict(list)
    for b in model.blocks:
        if b.layer_role == "artwork":
            by_panel[b.panel_id].append(b)
    out.append("\n== Artwork text by panel (reading order; [status] first 60 chars)")
    for p in model.panels + [None]:
        pid = p.id if p else None
        blocks = by_panel.get(pid, [])
        if not blocks:
            continue
        out.append(f"   {pid or '--'} {p.name if p else 'outside all panels'}")
        for b in blocks:
            tag = "" if b.visibility == "visible" else f" [{b.visibility.upper()}]"
            out.append(f"      {b.id}{tag} {_one_line(b.text)!r}")
    dieline = [b for b in model.blocks if b.layer_role != "artwork"]
    out.append(
        f"   dieline text: {len(dieline)} blocks ({', '.join(sorted({b.dieline_kind or '?' for b in dieline}))})"
    )

    # hidden
    out.append("\n== Hidden / partly hidden / outline-covered text")
    flagged = [b for b in model.blocks if b.layer_role == "artwork" and b.visibility != "visible"]
    if not flagged:
        out.append("   none")
    for b in flagged:
        out.append(
            f"   {b.id} {b.visibility:24s} coverage {b.coverage:.0%} by {b.occluded_by[:4]}"
            f"  render_check={b.render_check}  {_one_line(b.text, 50)!r}"
        )

    # render confirmation
    out.append("\n== Render check: geometry vs rendering (step B)")
    if not model.render_checks:
        out.append("   not run" if "seconds_render_check" not in model.stats else "   no candidate blocks")
    else:
        out.append(
            f"   {'block':16s} {'geometry':24s} {'rendered':>8s}  {'final':24s} {'check':10s} reason / text"
        )
        for r in model.render_checks:
            pct = "n/a" if r.render_visible_fraction is None else f"{r.render_visible_fraction:.0%}"
            out.append(
                f"   {r.block_id:16s} {r.geometric:24s} {pct:>8s}  {r.final:24s} {r.render_check:10s}"
                f" {r.reason} | {_one_line(r.text, 30)!r}"
            )
        agree = sum(r.render_check == "confirmed" for r in model.render_checks)
        out.append(
            f"   {agree}/{len(model.render_checks)} agree; 'rendered' = share of glyphs whose removal changes"
            f" the artwork-only rendering"
        )

    # barcode
    bc = model.barcode
    out.append("\n== Barcode")
    if not bc.found:
        out.append("   not found")
    else:
        out.append(f"   region {tuple(round(v) for v in bc.region)} from {bc.region_source}")
        out.append(
            f"   decoded {bc.symbology} '{bc.raw_text}' at {bc.dpi} dpi -> UPC-A {bc.upc_a} / GTIN-13 {bc.gtin13};"
            f" check digit ok: {bc.check_digit_ok}"
        )
        out.append(f"   printed digits: {bc.printed_digits}")
        out.append(f"   content sheet: {bc.spec_value!r} -> matches: {bc.matches_spec}")

    # warnings
    out.append(f"\n== Warnings ({len(model.warnings)})")
    for w in model.warnings:
        ids = f"  ids: {', '.join(w.item_ids[:8])}{' …' if len(w.item_ids) > 8 else ''}" if w.item_ids else ""
        out.append(f"   {w.code}: {w.message}{ids}")

    timing = ", ".join(
        f"{k.removeprefix('seconds_')} {v}s" for k, v in model.stats.items() if k.startswith("seconds_")
    )
    out.append(f"\n== Timing: {timing}")
    return "\n".join(out)


def _font(size: int):
    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # Pillow < 10.1
        return ImageFont.load_default()


def debug_png(model: PackModel, page: pymupdf.Page, path, zoom: float = 2.0) -> None:
    """Carton (artwork layers only) with panels, block boxes (coloured by visibility), graphics and barcode."""
    pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False)
    img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
    img = Image.blend(img, Image.new("RGB", img.size, (255, 255, 255)), 0.45)  # fade art so boxes read well
    draw = ImageDraw.Draw(img, "RGBA")
    f_small, f_mid = _font(int(9 * zoom)), _font(int(12 * zoom))

    def sc(v):
        return [c * zoom for c in v]

    for g in model.graphics:
        draw.rectangle(sc(g.bbox), outline=GRAPHIC_COLOR + (160,), width=1)
    for p in model.panels:
        draw.line([(x * zoom, y * zoom) for x, y in p.polygon], fill=PANEL_COLOR + (255,), width=3)
        if p.role in ("main", "glue", "whole_page"):
            x0, y0 = p.bbox[0] * zoom + 6, p.bbox[1] * zoom + 4
        else:  # small / folded faces: label inside the face, as the id only plus a short name
            pt = Polygon(p.polygon).representative_point()
            x0, y0 = pt.x * zoom - 20, pt.y * zoom
        label = f"{p.id} {p.name}{' [PDP]' if p.is_pdp else ''}"
        draw.rectangle(draw.textbbox((x0, y0), label, font=f_mid), fill=(255, 255, 255, 220))
        draw.text((x0, y0), label, fill=PANEL_COLOR, font=f_mid)
    for b in model.blocks:
        color = VIS_COLORS[b.visibility] if b.layer_role == "artwork" else STRUCTURAL_COLOR
        box = sc(b.bbox)
        if b.visibility == "hidden":
            draw.rectangle(box, fill=(220, 0, 0, 60))
            for x in range(int(box[0]), int(box[2]), 8):  # hatch
                draw.line([(x, box[1]), (min(x + (box[3] - box[1]), box[2]), box[3])], fill=(220, 0, 0, 140))
        draw.rectangle(box, outline=color + (255,), width=2 if b.layer_role == "artwork" else 1)
        tag = f"{b.id}"
        if b.layer_role == "artwork":
            tag += f" {b.ocg_xref}"
        draw.text((box[0] + 1, box[1] - 9 * zoom), tag, fill=color, font=f_small)
    if model.barcode.region:
        draw.rectangle(sc(model.barcode.region), outline=BARCODE_COLOR + (255,), width=3)
        draw.text(
            (model.barcode.region[0] * zoom, model.barcode.region[3] * zoom + 2),
            f"barcode {model.barcode.upc_a or model.barcode.raw_text or 'not decoded'}",
            fill=BARCODE_COLOR,
            font=f_mid,
        )
    legend = [
        ("panel outline", PANEL_COLOR),
        ("visible text (label = block id, OCG xref)", VIS_COLORS["visible"]),
        ("partially hidden", VIS_COLORS["partially_hidden"]),
        ("hidden (hatched)", VIS_COLORS["hidden"]),
        ("covered by outline copy", VIS_COLORS["covered_by_outline_copy"]),
        ("dieline text", STRUCTURAL_COLOR),
        ("graphic region", GRAPHIC_COLOR),
        ("barcode", BARCODE_COLOR),
    ]
    y = img.height - (len(legend) * 15 + 10) * zoom
    draw.rectangle([10, y - 6, 340 * zoom, img.height - 6], fill=(255, 255, 255, 235), outline=(0, 0, 0, 255))
    for text, color in legend:
        draw.rectangle([20, y + 3, 20 + 10 * zoom, y + 3 + 8 * zoom], fill=color + (255,))
        draw.text((30 + 10 * zoom, y), text, fill=(0, 0, 0), font=f_mid)
        y += 15 * zoom
    img.save(path)
