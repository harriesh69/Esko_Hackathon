"""Geometric visibility: is a text span covered by opaque artwork drawn *after* it?

Draw order comes from PyMuPDF's seqno (shared by text, drawings and images). For each artwork span, every
later-drawn opaque fill or image that overlaps it is an occluder. Coverage = fraction of the span's box
covered by the occluders' actual shapes (path polygons for fills, rectangles for images), sampled on a
0.5 pt grid.

  coverage < 5%      -> visible
  5% .. 90%          -> partially_hidden
  >= 90%             -> hidden, unless the occluders are glyph-sized shapes in the span's own colour
                        (an outlined copy of the same text) -> covered_by_outline_copy (counts as visible)

This is the fast first pass. Render confirmation (visibility_render.py, Phase 1 step B) checks the doubtful
cases by actually rendering.
"""

from __future__ import annotations

import math

import numpy as np
import shapely
from shapely.geometry import Polygon
from shapely.ops import unary_union

from esko_brief.extract.panels import _flatten_bezier
from esko_brief.model.pack_model import Drawing, ImageItem, Span

GRID_PT = 0.5
MAX_GRID = 160
VISIBLE_BELOW = 0.05
HIDDEN_FROM = 0.90
OUTLINE_COLOR_TOL = 0.1
OUTLINE_MAX_AREA_RATIO = 3.0


def _subpaths(items: list) -> list[list[tuple[float, float]]]:
    """Split a PyMuPDF drawing's items into point lists, one per subpath."""
    paths: list[list[tuple[float, float]]] = []
    cur: list[tuple[float, float]] = []

    def start(p):
        nonlocal cur
        if cur and (abs(cur[-1][0] - p[0]) > 0.01 or abs(cur[-1][1] - p[1]) > 0.01):
            paths.append(cur)
            cur = []
        if not cur:
            cur.append(p)

    for it in items:
        kind = it[0]
        if kind == "l":
            start((it[1].x, it[1].y))
            cur.append((it[2].x, it[2].y))
        elif kind == "c":
            start((it[1].x, it[1].y))
            cur.extend(_flatten_bezier(it[1], it[2], it[3], it[4])[1:])
        elif kind == "re":
            if cur:
                paths.append(cur)
                cur = []
            r = it[1]
            paths.append([(r.x0, r.y0), (r.x1, r.y0), (r.x1, r.y1), (r.x0, r.y1)])
        elif kind == "qu":
            if cur:
                paths.append(cur)
                cur = []
            q = it[1]
            paths.append([(q.ul.x, q.ul.y), (q.ur.x, q.ur.y), (q.lr.x, q.lr.y), (q.ll.x, q.ll.y)])
    if cur:
        paths.append(cur)
    return [p for p in paths if len(p) >= 3]


def fill_shape(raw_drawing: dict):
    """Approximate filled area of a drawing (union of its closed subpaths)."""
    polys = []
    for pts in _subpaths(raw_drawing["items"]):
        poly = Polygon(pts)
        if not poly.is_valid:
            poly = poly.buffer(0)
        if poly.area > 0:
            polys.append(poly)
    if not polys:
        return None
    return unary_union(polys) if len(polys) > 1 else polys[0]


def is_opaque_fill(d: Drawing) -> bool:
    return d.fill is not None and "f" in d.kind and (d.fill_opacity is None or d.fill_opacity >= 0.99)


def _intersects(a, b) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def _color_close(a, b, tol=OUTLINE_COLOR_TOL) -> bool:
    if a is None or b is None or len(a) != len(b):
        return False
    return all(abs(x - y) <= tol for x, y in zip(a, b, strict=True))


def geometric_visibility(
    spans: list[Span], drawings: list[Drawing], images: list[ImageItem], raw_by_id: dict[str, dict]
) -> None:
    """Set coverage / visibility / occluded_by on artwork spans (in place)."""
    occluders = [d for d in drawings if d.layer_role == "artwork" and is_opaque_fill(d)]
    occ_images = [im for im in images if im.layer_role == "artwork"]
    shape_cache: dict[str, object] = {}

    def shape_of(d: Drawing):
        if d.id not in shape_cache:
            shape_cache[d.id] = None if d.is_rect else fill_shape(raw_by_id[d.id])
        return shape_cache[d.id]

    for s in spans:
        if s.layer_role != "artwork" or s.off_page or s.render == "invisible" or not s.text.strip():
            continue
        x0, y0, x1, y1 = s.bbox
        if x1 - x0 <= 0 or y1 - y0 <= 0:
            continue
        later = [d for d in occluders if d.seqno > s.seqno and _intersects(d.rect, s.bbox)]
        later_img = [im for im in occ_images if im.seqno > s.seqno and _intersects(im.bbox, s.bbox)]
        if not later and not later_img:
            continue

        nx = min(MAX_GRID, max(2, math.ceil((x1 - x0) / GRID_PT)))
        ny = min(MAX_GRID, max(2, math.ceil((y1 - y0) / GRID_PT)))
        xs = np.linspace(x0, x1, nx + 2)[1:-1]
        ys = np.linspace(y0, y1, ny + 2)[1:-1]
        X, Y = np.meshgrid(xs, ys)
        covered = np.zeros_like(X, dtype=bool)
        contributors: list[tuple[str, object]] = []

        for d in later:
            if d.is_rect:
                rx0, ry0, rx1, ry1 = d.rect
                hit = (rx0 <= X) & (rx1 >= X) & (ry0 <= Y) & (ry1 >= Y)
            else:
                shp = shape_of(d)
                if shp is None:
                    continue
                hit = shapely.contains_xy(shp, X, Y)
            if hit.any():
                covered |= hit
                contributors.append((d.id, d))
        for im in later_img:
            rx0, ry0, rx1, ry1 = im.bbox
            hit = (rx0 <= X) & (rx1 >= X) & (ry0 <= Y) & (ry1 >= Y)
            if hit.any():
                covered |= hit
                contributors.append((im.id, im))

        cov = float(covered.mean())
        s.coverage = round(cov, 3)
        s.occluded_by = [cid for cid, _ in contributors][:10]
        if cov < VISIBLE_BELOW:
            s.visibility = "visible"
        elif cov < HIDDEN_FROM:
            s.visibility = "partially_hidden"
        else:
            span_area = (x1 - x0) * (y1 - y0)
            outline = all(
                isinstance(o, Drawing)
                and _color_close(o.fill, s.color)
                and (o.rect[2] - o.rect[0]) * (o.rect[3] - o.rect[1]) <= OUTLINE_MAX_AREA_RATIO * span_area
                for _, o in contributors
            )
            s.visibility = "covered_by_outline_copy" if outline else "hidden"


def aggregate(statuses: list[str]) -> str:
    """Block visibility from its spans' visibility."""
    if not statuses:
        return "visible"
    if all(v == "hidden" for v in statuses):
        return "hidden"
    if any(v in ("hidden", "partially_hidden") for v in statuses):
        return "partially_hidden"
    if any(v == "covered_by_outline_copy" for v in statuses):
        return "covered_by_outline_copy"
    return "visible"
