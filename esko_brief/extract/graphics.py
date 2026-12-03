"""Graphic regions: clusters of artwork drawings and images (logos, certification marks, frames, photos).

Phase 2 classifies them (logo / mark / nutrition frame); here we only group by proximity within a panel.
Background fills (more than half of their panel) are not graphics and are left out.
"""

from __future__ import annotations

from collections import Counter

import pymupdf

from esko_brief.extract.panels import PanelIndex
from esko_brief.model.pack_model import Drawing, GraphicRegion, ImageItem, Panel, TextBlock
from esko_brief.pdf_util import intersect_bbox, union_bbox

BACKGROUND_FRACTION = 0.5
JOIN_PT = 1.0


def graphic_regions(
    drawings: list[Drawing],
    images: list[ImageItem],
    panels: list[Panel],
    index: PanelIndex,
    blocks: list[TextBlock],
) -> tuple[list[GraphicRegion], int]:
    """(regions, number of background fills skipped)."""
    area_of = {p.id: p.area for p in panels}
    box_of = {p.id: p.bbox for p in panels}
    items: list[tuple[str, tuple, str | None, bool]] = []  # (id, rect, panel, is_image)
    skipped = 0
    for d in drawings:
        if d.layer_role != "artwork":
            continue
        w, h = d.rect[2] - d.rect[0], d.rect[3] - d.rect[1]
        if w <= 0.01 and h <= 0.01:
            continue  # a path with no extent at all draws nothing
        pid, _ = index.assign(d.rect)
        if pid and w * h > BACKGROUND_FRACTION * area_of.get(pid, float("inf")):
            skipped += 1
            continue
        items.append((d.id, d.rect, pid, False))
    big_images = set()
    for im in images:
        if im.layer_role != "artwork":
            continue
        pid, _ = index.assign(im.bbox)
        w, h = im.bbox[2] - im.bbox[0], im.bbox[3] - im.bbox[1]
        if pid and w * h > BACKGROUND_FRACTION * area_of.get(pid, float("inf")):
            big_images.add(im.id)  # large photos stay as their own region
        # show only the part that prints: the clip path if known, else the panel it mostly sits on
        shown = im.bbox
        if im.clip_bbox is not None:
            shown = intersect_bbox(im.bbox, im.clip_bbox) or im.bbox
        elif pid in box_of:
            shown = intersect_bbox(im.bbox, box_of[pid]) or im.bbox
        items.append((im.id, shown, index.assign(shown)[0] or pid, True))

    parent = list(range(len(items)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    rects = [pymupdf.Rect(r) + (-JOIN_PT, -JOIN_PT, JOIN_PT, JOIN_PT) for _, r, _, _ in items]
    for i in range(len(items)):
        if items[i][0] in big_images:
            continue
        for j in range(i + 1, len(items)):
            if items[j][0] in big_images or items[i][2] != items[j][2]:
                continue
            if rects[i].intersects(rects[j]):
                parent[find(i)] = find(j)

    groups: dict[int, list[int]] = {}
    for i in range(len(items)):
        groups.setdefault(find(i), []).append(i)

    fills = {d.id: d.fill for d in drawings}
    regions = []
    for n, members in enumerate(sorted(groups.values(), key=lambda m: (items[m[0]][2] or "", min(m))), 1):
        # plain min/max: pymupdf's include_rect ignores zero-height boxes (e.g. horizontal rule lines)
        rect = pymupdf.Rect(union_bbox(items[i][1] for i in members))
        inside = [
            b.id
            for b in blocks
            if b.layer_role == "artwork"
            and rect.contains(pymupdf.Point((b.bbox[0] + b.bbox[2]) / 2, (b.bbox[1] + b.bbox[3]) / 2))
        ]
        colors = Counter(fills[items[i][0]] for i in members if not items[i][3] and fills.get(items[i][0]))
        pid, overlap = index.assign(tuple(rect))
        regions.append(
            GraphicRegion(
                id=f"g{n:03d}",
                bbox=tuple(round(v, 2) for v in rect),
                panel_id=pid,
                panel_overlap=overlap if len(overlap) > 1 else [],
                drawing_ids=[items[i][0] for i in members if not items[i][3]],
                image_ids=[items[i][0] for i in members if items[i][3]],
                block_ids_inside=inside,
                fill_colors=[tuple(round(v, 3) for v in c) for c, _ in colors.most_common(3)],
            )
        )
    return regions, skipped
