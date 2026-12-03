"""Panels: faces of the dieline (Cut + Crease geometry), named from the dieline's own label text.

1. Every cut/crease path (selected by layer *role*, i.e. by OCG xref) becomes line segments. Béziers are
   flattened, straight segments are extended by 1 pt so near-miss joints still cross, then shapely nodes them
   (unary_union) and polygonize() returns the enclosed faces.
2. Dieline labels ("Front panel", "Principal Display Panel", glue codes) name the face they sit in.
   The main row is the band of faces carrying side-panel labels. Faces above/below it get positional names
   ("Top panel above Front panel"), faces beyond those are tuck flaps.
"""

from __future__ import annotations

import re
import statistics
from dataclasses import dataclass, field

from shapely import box, polygonize, unary_union
from shapely.geometry import LineString, Point, Polygon

from esko_brief.model.pack_model import BBox, Panel, TextLine
from esko_brief.rules_loader import load_rules

SIDE_WORDS = {"front", "back", "left", "right", "side", "end"}
VERTICAL_WORDS = {"top", "bottom", "base", "lid"}
EXTEND_PT = 1.0
MIN_FACE_FRACTION = 0.005


# --------------------------------------------------------------------------------------------- geometry


def _flatten_bezier(p0, c1, c2, p3, n: int = 8) -> list[tuple[float, float]]:
    pts = []
    for i in range(n + 1):
        t = i / n
        a, b, c, d = (1 - t) ** 3, 3 * (1 - t) ** 2 * t, 3 * (1 - t) * t**2, t**3
        pts.append((a * p0.x + b * c1.x + c * c2.x + d * p3.x, a * p0.y + b * c1.y + c * c2.y + d * p3.y))
    return pts


def _extend(p, q, by: float) -> tuple[tuple[float, float], tuple[float, float]]:
    dx, dy = q[0] - p[0], q[1] - p[1]
    length = (dx * dx + dy * dy) ** 0.5
    if length == 0:
        return p, q
    ux, uy = dx / length * by, dy / length * by
    return (p[0] - ux, p[1] - uy), (q[0] + ux, q[1] + uy)


def dieline_segments(raw_drawings: list[dict]) -> list[LineString]:
    """Line segments of the given drawing paths (callers pass only cut / crease drawings)."""
    segs: list[LineString] = []
    for d in raw_drawings:
        for it in d["items"]:
            kind = it[0]
            if kind == "l":
                p, q = _extend((it[1].x, it[1].y), (it[2].x, it[2].y), EXTEND_PT)
                segs.append(LineString([p, q]))
            elif kind == "c":
                segs.append(LineString(_flatten_bezier(it[1], it[2], it[3], it[4])))
            elif kind == "re":
                r = it[1]
                segs.append(
                    LineString([(r.x0, r.y0), (r.x1, r.y0), (r.x1, r.y1), (r.x0, r.y1), (r.x0, r.y0)])
                )
            elif kind == "qu":
                q = it[1]
                pts = [
                    (q.ul.x, q.ul.y),
                    (q.ur.x, q.ur.y),
                    (q.lr.x, q.lr.y),
                    (q.ll.x, q.ll.y),
                    (q.ul.x, q.ul.y),
                ]
                segs.append(LineString(pts))
    return [s for s in segs if s.length > 0]


def build_faces(segments: list[LineString]) -> list[Polygon]:
    if not segments:
        return []
    noded = unary_union(segments)
    parts = list(getattr(noded, "geoms", [noded]))
    faces = [g for g in polygonize(parts).geoms if g.area > 0]
    if not faces:
        return []
    total = sum(f.area for f in faces)
    return [f for f in faces if f.area >= MIN_FACE_FRACTION * total]


def crease_connected(
    faces: list[Polygon], crease_segments: list[LineString], seeds: list[Point]
) -> tuple[list[Polygon], list[Polygon]]:
    """(carton faces, waste faces). Carton panels are joined by creases; die-cut waste touches them only
    along cut lines. Starting from the faces holding a seed point (dieline labels), walk across shared
    edges that are mostly crease. With no creases or no seeds, every face is kept."""
    if not crease_segments or not faces:
        return faces, []
    crease = unary_union(crease_segments).buffer(0.6)
    start = {i for i, f in enumerate(faces) if any(f.contains(p) for p in seeds)}
    if not start:
        start = {max(range(len(faces)), key=lambda i: faces[i].area)}
    kept, todo = set(start), list(start)
    while todo:
        i = todo.pop()
        for j, g in enumerate(faces):
            if j in kept:
                continue
            shared = faces[i].boundary.intersection(g.boundary)
            if shared.length < 1.0:
                continue
            if shared.intersection(crease).length >= 0.5 * shared.length:
                kept.add(j)
                todo.append(j)
    return [f for i, f in enumerate(faces) if i in kept], [f for i, f in enumerate(faces) if i not in kept]


# ------------------------------------------------------------------------------------------------ labels


@dataclass
class Label:
    kind: str
    word: str | None  # panel word for panel_name labels ("front", ...)
    text: str
    point: Point
    line_id: str


def classify_dieline_text(text: str, cfg: dict | None = None) -> tuple[str | None, str | None]:
    """(dieline_kind, panel word) for one line of dieline text."""
    cfg = cfg or load_rules("dieline_labels.yaml")
    norm = re.sub(r"\s+", " ", text).strip()
    for rule in cfg["labels"]:
        m = re.search(rule["pattern"], norm, re.I)
        if m:
            word = m.group(1).lower() if rule["kind"] == "panel_name" and m.groups() else None
            return rule["kind"], word
    return None, None


def collect_labels(lines: list[TextLine]) -> list[Label]:
    out = []
    for ln in lines:
        if ln.layer_role == "artwork":
            continue
        kind, word = classify_dieline_text(ln.text)
        if kind in {"panel_name", "pdp", "glue_code", "copy_free"}:
            x0, y0, x1, y1 = ln.bbox
            out.append(Label(kind, word, ln.text, Point((x0 + x1) / 2, (y0 + y1) / 2), ln.id))
    return out


# ------------------------------------------------------------------------------------------------ naming


@dataclass
class _Face:
    poly: Polygon
    labels: list[Label] = field(default_factory=list)
    glue: bool = False
    name: str = ""
    role: str = "other"
    is_pdp: bool = False
    level: int = 0  # 0 = main row, 1 = adjacent to main row, 2+ = beyond (tuck)
    parent: _Face | None = None

    @property
    def bounds(self) -> BBox:
        return tuple(self.poly.bounds)

    @property
    def cy(self) -> float:
        return (self.bounds[1] + self.bounds[3]) / 2

    @property
    def cx(self) -> float:
        return (self.bounds[0] + self.bounds[2]) / 2

    def words(self, kinds=("panel_name",)) -> list[str]:
        return [lb.word for lb in self.labels if lb.kind in kinds and lb.word]


def _h_overlap(a: BBox, b: BBox) -> float:
    return max(0.0, min(a[2], b[2]) - max(a[0], b[0]))


def _touches(a: _Face, b: _Face, min_shared: float = 1.0) -> bool:
    """Faces are adjacent when they share an edge (not just a corner)."""
    if a.poly.distance(b.poly) > 0.5:
        return False
    return a.poly.boundary.intersection(b.poly.boundary).length >= min_shared


def name_panels(faces: list[Polygon], labels: list[Label], glue_points: list[Point], warn) -> list[Panel]:
    """Turn faces into named Panels. `warn(code, message, ids)` records uncertainties."""
    fs = [_Face(poly=f) for f in faces]
    for lb in labels:
        hit = next((f for f in fs if f.poly.contains(lb.point)), None)
        if hit is not None:
            hit.labels.append(lb)
    for f in fs:
        f.glue = any(f.poly.contains(p) for p in glue_points) or any(
            lb.kind == "glue_code" for lb in f.labels
        )
        f.is_pdp = any(lb.kind == "pdp" for lb in f.labels)

    side = [f for f in fs if set(f.words()) & SIDE_WORDS]
    if side:
        band = (statistics.median(f.bounds[1] for f in side), statistics.median(f.bounds[3] for f in side))
        band_h = band[1] - band[0]

        def in_band(f: _Face) -> bool:
            h = f.bounds[3] - f.bounds[1]
            return band[0] - 2 <= f.cy <= band[1] + 2 and h >= 0.5 * band_h

        main = [f for f in fs if in_band(f)]
    else:
        band, main = None, []

    # main row
    name_count: dict[str, int] = {}
    unnamed = 0
    for f in sorted(main, key=lambda f: f.cx):
        f.level, f.role = 0, "main"
        words = [w for w in f.words() if w in SIDE_WORDS]
        if words:
            base = f"{words[0].capitalize()} panel"
            if len(set(words)) > 1:
                warn("PANEL_LABEL_CONFLICT", f"face has several panel labels {sorted(set(words))}", [])
            name_count[base] = name_count.get(base, 0) + 1
            f.name = base if name_count[base] == 1 else f"{base} ({name_count[base]})"
            if name_count[base] > 1:
                warn("DUPLICATE_PANEL_LABEL", f"two main-row faces are labelled '{base}'", [])
        elif f.glue:
            f.name, f.role = "Glue flap", "glue"
        else:
            unnamed += 1
            f.name = f"Unnamed main panel {unnamed}"
            warn(
                "PANEL_UNNAMED",
                f"main-row face at {tuple(round(v) for v in f.bounds)} has no dieline label",
                [],
            )

    # faces outside the main row: breadth-first outward from the band
    rest = [f for f in fs if f not in main]
    frontier = main
    level = 0
    while rest and frontier:
        level += 1
        nxt = []
        for f in list(rest):
            parents = [p for p in frontier if _touches(f, p)]
            if not parents:
                continue
            f.parent = max(parents, key=lambda p: _h_overlap(f.bounds, p.bounds))
            f.level = level
            nxt.append(f)
            rest.remove(f)
        frontier = nxt

    fold_count: dict[int, int] = {}
    for f in sorted((f for f in fs if f.level >= 1), key=lambda f: (f.level, f.cx)):
        above = band is not None and f.cy < band[0]
        pos, rel = ("Top", "above") if above else ("Bottom", "below")
        if f.level >= 2:
            p = f.parent.bounds
            beyond = f.bounds[3] <= p[1] + 1 if above else f.bounds[1] >= p[3] - 1
            if beyond:
                f.name, f.role = f"Tuck flap {rel} {f.parent.name}", "tuck"
            else:
                # a fold segment beside its parent (e.g. the triangles of a gusseted dust flap)
                k = fold_count[id(f.parent)] = fold_count.get(id(f.parent), 0) + 1
                f.name, f.role = f"{f.parent.name} (fold {k})", f.parent.role
            continue
        side_dup = [w for w in f.words() if w in SIDE_WORDS]
        if side_dup:
            warn(
                "DUPLICATE_PANEL_LABEL",
                f"dieline label '{side_dup[0].capitalize()} panel' also appears outside the main row; "
                f"named by position instead",
                [lb.line_id for lb in f.labels],
            )
        has_tuck = any(
            g.parent is f and (g.bounds[3] <= f.bounds[1] + 1 if above else g.bounds[1] >= f.bounds[3] - 1)
            for g in fs
        )
        noun = "panel" if (has_tuck or f.words()) else "flap"
        f.name = f"{pos} {noun} {rel} {f.parent.name}"
        f.role = "top" if above else "bottom"
        if f.glue and not f.words():
            f.name, f.role = f"Glue flap {rel} {f.parent.name}", "glue"

    orphan = 0
    for f in fs:
        if not f.name:
            orphan += 1
            f.name, f.role = f"Panel {orphan}", "other"
            warn("PANEL_UNNAMED", f"face at {tuple(round(v) for v in f.bounds)} could not be named", [])

    pdps = [f for f in fs if f.is_pdp]
    if not pdps:
        front = [f for f in fs if f.role == "main" and f.name.startswith("Front panel")]
        if len(front) == 1:
            front[0].is_pdp = True
            warn(
                "PDP_INFERRED",
                "no 'Principal Display Panel' label; using the face labelled 'Front panel'",
                [],
            )
        else:
            warn("NO_PDP", "could not identify the principal display panel", [])
    elif len(pdps) > 1:
        warn("MULTIPLE_PDP", f"{len(pdps)} faces carry a 'Principal Display Panel' label", [])

    order = {"main": 0, "glue": 1, "top": 2, "tuck": 3, "bottom": 4, "other": 5}
    fs.sort(key=lambda f: (order.get(f.role, 9), f.level, f.cx))
    panels = []
    for i, f in enumerate(fs, start=1):
        panels.append(
            Panel(
                id=f"p{i:02d}",
                name=f.name,
                role=f.role,
                is_pdp=f.is_pdp,
                polygon=[(round(x, 2), round(y, 2)) for x, y in f.poly.exterior.coords],
                bbox=tuple(round(v, 2) for v in f.bounds),
                area=round(f.poly.area, 1),
                dieline_labels=[lb.text for lb in f.labels],
            )
        )
    return panels


def whole_page_panel(width: float, height: float) -> Panel:
    return Panel(
        id="p01",
        name="Whole page (no dieline found)",
        role="whole_page",
        polygon=[(0, 0), (width, 0), (width, height), (0, height), (0, 0)],
        bbox=(0, 0, width, height),
        area=round(width * height, 1),
    )


# ------------------------------------------------------------------------------------------- assignment


class PanelIndex:
    def __init__(self, panels: list[Panel]):
        self.items = [(p.id, Polygon(p.polygon)) for p in panels]

    def assign(self, bbox: BBox) -> tuple[str | None, list[tuple[str, float]]]:
        """(best panel id, [(panel id, overlap fraction)] for every panel the bbox touches)."""
        x0, y0, x1, y1 = bbox
        if x1 - x0 <= 0 or y1 - y0 <= 0:
            pt = Point((x0 + x1) / 2, (y0 + y1) / 2)
            for pid, poly in self.items:
                if poly.covers(pt):
                    return pid, [(pid, 1.0)]
            return None, []
        b = box(x0, y0, x1, y1)
        overlaps = []
        for pid, poly in self.items:
            if poly.intersects(b):
                frac = poly.intersection(b).area / b.area
                if frac > 0.001:
                    overlaps.append((pid, round(frac, 3)))
        overlaps.sort(key=lambda t: -t[1])
        return (overlaps[0][0] if overlaps else None), overlaps
