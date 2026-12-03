"""Human-readable Phase 2 summary and element debug PNG."""

from __future__ import annotations

from collections import Counter

import pymupdf
from PIL import Image, ImageDraw

from esko_brief.extract.report import _font, _one_line
from esko_brief.pipeline.classify import ClassifyResult

KIND_COLORS = {
    "nutrition": (200, 0, 0),
    "ingredients": (0, 120, 220),
    "allergen": (230, 120, 0),
    "claim": (150, 0, 180),
    "net_qty": (0, 160, 0),
    "barcode": (220, 0, 170),
    "mark": (0, 170, 200),
    "photo": (150, 150, 150),
    "unclassified": (0, 0, 0),
}


def _color(kind: str):
    for prefix, c in KIND_COLORS.items():
        if kind.startswith(prefix):
            return c
    return (40, 90, 40)


def _vis(e) -> str:
    return {"visible": "V", "hidden": "H", "partially_hidden": "P", "covered_by_outline_copy": "O"}.get(
        e.visibility, "?"
    )


def summary_text(r: ClassifyResult, show_all: bool = False) -> str:
    cp, out = r.elements, []
    els = [e for e in cp.elements if show_all or e.kind != "dieline_label"]
    out.append(
        f"== Element inventory ({len(cp.elements)} elements; pack model {'from cache' if r.cache_hit else 'built'})"
    )
    out.append(
        "   visible: V visible, H hidden, P partly hidden, O covered by an outline copy (content visible)"
    )
    out.append(f"   {'id':5s} {'kind':20s} {'conf':5s} {'panel':30s} vis copies  text / description")
    for e in els:
        n_copies = sum(1 for c in e.copies if c.role == "copy")
        desc = _one_line(e.text) if e.text else f"[{e.reason[:58]}]"
        if e.identified_as:
            desc = f"[{e.mark_type}: {e.identified_as}]"
        out.append(
            f"   {e.id:5s} {e.kind:20s} {e.confidence[:5]:5s} {str(e.panel_name)[:30]:30s}  {_vis(e)}   {n_copies:>3}   {desc}"
        )
    if not show_all:
        n = sum(1 for e in cp.elements if e.kind == "dieline_label")
        out.append(f"   (+ {n} dieline_label elements not listed; use --all)")

    kinds = Counter(e.kind for e in cp.elements)
    conf = Counter(e.confidence for e in cp.elements)
    out.append("\n== Counts (for checking by eye)")
    out.append("   by confidence: " + ", ".join(f"{k} {v}" for k, v in sorted(conf.items())))
    out.append("   by kind: " + ", ".join(f"{k} {v}" for k, v in sorted(kinds.items())))
    multi = [
        (e.id, e.kind, sum(c.role == "copy" for c in e.copies))
        for e in cp.elements
        if any(c.role == "copy" for c in e.copies)
    ]
    out.append("   elements with copies: " + ", ".join(f"{i} ({k}) x{n}" for i, k, n in multi))

    ai = [e for e in cp.elements if e.confidence == "AI_SUGGESTED"]
    if ai:
        out.append(f"\n== AI_SUGGESTED ({len(ai)}) - confirm each")
        for e in ai:
            what = e.identified_as or _one_line(e.text, 40)
            out.append(f"   {e.id} {e.kind:15s} {what[:40]!r:44} why: {_one_line(e.reason, 110)}")
    if "llm_calls" in cp.stats:
        out.append(
            f"   LLM: {cp.stats['llm_calls']} live call(s), {cp.stats['llm_cache_hits']} from cache,"
            f" ${cp.stats['llm_cost_usd_this_run']:.4f} this run, ${cp.stats['llm_cost_usd_total']:.4f} total"
        )

    for e in cp.of_kind("ingredients"):
        il = e.ingredients
        out.append(f"\n== Ingredients ({e.id}, {len(il.items)} items)")
        for i in il.items:
            extra = []
            if i.percent is not None:
                extra.append(f"{i.percent_text}")
            if i.sub_items:
                extra.append("sub: " + ", ".join(s.name for s in i.sub_items))
            if i.qualifier:
                extra.append(f"qualifier: {i.qualifier}")
            out.append(f"   {i.pos:2d}. {i.name}" + (f"   [{'; '.join(extra)}]" if extra else ""))
    for e in cp.of_kind("allergen"):
        a = e.allergens
        out.append(f"\n== Allergen statement ({e.id}): contains {a.contains}; may contain {a.may_contain}")

    for e in cp.elements:
        t = e.nutrition
        if not t:
            continue
        head = f"\n== {e.kind} ({e.id}, {'HIDDEN' if t.hidden else 'visible'}): format {t.format}, basis {t.basis}, {len(t.rows)} rows"
        if t.servings_per_container is not None or t.serving_size_text:
            head += f"; servings {t.servings_per_container:g}" if t.servings_per_container is not None else ""
            head += f"; serving size '{t.serving_size_text}'"
        out.append(head)
        for row in t.rows:
            pct = f"{row.percent:g}%" if row.percent is not None else ""
            unit = (row.unit or "") + ("*" if row.unit_implied else "")
            parent = f"  (part of {row.parent})" if row.parent else ""
            out.append(
                f"   {str(row.nutrient):20s} {row.label[:28]:28s} {row.amount_text or '':>6} {unit:6s} {pct:>6}{parent}"
            )
        if t.unparsed:
            out.append(f"   unparsed: {t.unparsed}")

    if r.spec:
        out.append(f"\n== Content sheet ({len(r.spec.fields)} fields, {len(r.spec.nutrients)} nutrients)")
        for f in r.spec.fields:
            note = "  [note]" if f.note else ""
            out.append(f"   {str(f.key):27s} {f.cell.split('!')[-1]:5s} {_one_line(f.value, 50)!r}{note}")
    if r.diff:
        d = r.diff
        out.append(f"\n== Spec vs artwork: {len(d.diffs)} differences, {len(d.matches)} matches")
        out.append(
            f"   {'id':5s} {'kind':15s} {'field':20s} {'item':22s} spec  ->  artwork   | where | detail"
        )
        for x in d.diffs:
            sv = _one_line(x.spec_value or "-", 34)
            av = _one_line(x.artwork_value or "-", 34)
            where = f"{(x.spec_location or '-').split('!')[-1]} / {x.artwork_element_id or '-'}{' (hidden)' if x.artwork_hidden else ''}"
            out.append(
                f"   {x.id:5s} {x.kind:15s} {x.field:20s} {str(x.item or '')[:22]:22s} {sv!r} -> {av!r} | {where} | {x.detail}"
            )
        out.append("   matched (not listed above): " + ", ".join(d.matches))
        for sm in d.suggested_matches:
            out.append(
                f"   SUGGESTED MATCH (AI, confirm): {sm.field} '{sm.item}' ~ {sm.element_id} '{sm.identified_as}'"
            )

    warnings = cp.warnings + (r.spec.warnings if r.spec else [])
    out.append(f"\n== Warnings ({len(warnings)})")
    for w in warnings:
        ids = f"  ids: {', '.join(w.item_ids[:8])}{' …' if len(w.item_ids) > 8 else ''}" if w.item_ids else ""
        out.append(f"   {w.code}: {w.message}{ids}")
    return "\n".join(out)


def debug_png(r: ClassifyResult, path, zoom: float = 2.0) -> None:
    page = r.ctx.art_doc[0]
    pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False)
    img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
    img = Image.blend(img, Image.new("RGB", img.size, (255, 255, 255)), 0.5)
    draw = ImageDraw.Draw(img, "RGBA")
    font = _font(int(9 * zoom))
    for e in r.elements.elements:
        if e.kind == "dieline_label":
            continue
        c = _color(e.kind)
        box = [v * zoom for v in e.bbox]
        width = 1 if e.kind in ("decorative", "photo") else 3
        draw.rectangle(box, outline=c + (255,), width=width)
        if not e.visible:
            draw.rectangle(box, fill=(200, 0, 0, 50))
        label = f"{e.id} {e.kind}{'?' if e.confidence != 'RULE' else ''}"
        tb = draw.textbbox((box[0] + 2, box[1] + 2), label, font=font)
        draw.rectangle(tb, fill=(255, 255, 255, 220))
        draw.text((box[0] + 2, box[1] + 2), label, fill=c, font=font)
    img.save(path)
