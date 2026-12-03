"""Findings as a text table and as numbered boxes on the artwork."""

from __future__ import annotations

import textwrap
from collections import Counter

import pymupdf
from PIL import Image, ImageDraw, ImageFont

from esko_brief.pipeline.auditor import Finding
from esko_brief.pipeline.classify import ClassifyResult

COLORS = {"ERROR": (200, 0, 0), "WARNING": (200, 120, 0), "REVIEW": (40, 70, 200)}


def summary_text(findings: list[Finding], r: ClassifyResult) -> str:
    counts = Counter(f.severity for f in findings)
    out = [
        f"== Findings on the current artwork ({len(findings)}): "
        + ", ".join(f"{counts[s]} {s}" for s in COLORS)
    ]
    for f in findings:
        out.append(f"{f.id} {f.severity:7s} {f.check:20s} [{', '.join(f.evidence)}] {f.rule_ref or ''}")
        out += textwrap.wrap(f.explanation, 110, initial_indent="     ", subsequent_indent="     ")
        if f.review_reasons:
            out.append(f"     REVIEW because: {'; '.join(f.review_reasons)}")
    for w in r.elements.warnings:
        if w.code.startswith(("LLM_", "AI_")):
            out.append(f"NOTE {w.code}: {w.message}")
    return "\n".join(out)


def debug_png(findings: list[Finding], r: ClassifyResult, path, zoom: float = 2.0) -> None:
    pix = r.ctx.art_doc[0].get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False)
    img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
    draw = ImageDraw.Draw(img)
    font = ImageFont.load_default(size=int(8 * zoom))
    boxes = {e.id: e.union_bbox for e in r.elements.elements}
    labels: dict[str, list[Finding]] = {}
    for f in findings:
        for ref in f.evidence:
            if ref in boxes:
                labels.setdefault(ref, []).append(f)
    for ref, hits in labels.items():
        color = COLORS[hits[0].severity]  # findings are sorted: the first is the most severe
        box = [v * zoom for v in boxes[ref]]
        draw.rectangle(box, outline=color, width=3)
        text = ",".join(str(int(f.id[1:])) for f in hits)
        tb = draw.textbbox((box[0], box[1]), text, font=font)
        draw.rectangle(tb, fill=color)
        draw.text((box[0], box[1]), text, fill=(255, 255, 255), font=font)
    img.save(path)
