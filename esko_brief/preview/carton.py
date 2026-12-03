"""How the detected dieline panels fold into a carton, for the 3D view.

The principal display panel is the root. Main panels hang off each other left and right in sheet order (a tube);
top, bottom and tuck panels hang off the edge they share with their parent. The browser folds every child 90 degrees
about its hinge, so the result only depends on which edges the panels share on the flat sheet. A carton without
a principal display panel and at least two main panels gets no 3D view.
"""

from __future__ import annotations

from esko_brief.model.pack_model import Panel

TOL = 3.0  # pt: shared edges on a dieline meet to within a few points


def _box(p: Panel) -> tuple[float, float, float, float]:
    b = p.bbox
    return (b.x0, b.y0, b.x1, b.y1) if hasattr(b, "x0") else tuple(b)


def _x_overlap(a, b) -> float:
    return max(0.0, min(a[2], b[2]) - max(a[0], b[0])) / max(1.0, min(a[2] - a[0], b[2] - b[0]))


def _node(p: Panel, parent: str | None, side: str | None, layer: int = 0) -> dict:
    return {"id": p.id, "name": p.name, "role": p.role, "bbox": [round(v, 1) for v in _box(p)], "parent": parent,
            "side": side, "layer": layer}  # fmt: skip


def carton_tree(panels: list[Panel]) -> dict:
    """{'ok': bool, 'why': str, 'nodes': [...]} with nodes parents-first; layer orders flaps that close on one face."""
    main = sorted((p for p in panels if p.role == "main"), key=lambda p: _box(p)[0])
    pdp = next((p for p in main if p.is_pdp), None)
    if pdp is None or len(main) < 2:
        return {
            "ok": False,
            "why": "the 3D view needs a carton dieline with a principal display panel",
            "nodes": [],
        }

    nodes = [_node(pdp, None, None)]
    i = main.index(pdp)
    chain = {pdp.id: 0}
    for step, (seq, side) in enumerate(((main[i + 1 :], "right"), (main[:i][::-1], "left"))):
        prev = pdp
        for p in seq:
            a, b = _box(prev), _box(p)
            touching = abs(a[2] - b[0]) < TOL if side == "right" else abs(a[0] - b[2]) < TOL
            if not touching:
                break
            nodes.append(_node(p, prev.id, side))
            chain[p.id] = chain[prev.id] + 1
            prev = p
        del step

    # the face opposite the display panel closes under its lid; side flaps go first, the display panel's lid last
    opposite = max(chain, key=lambda k: (chain[k], k)) if len(chain) > 2 else None
    placed = {n["id"] for n in nodes}
    flaps = [p for p in panels if p.role in ("top", "bottom") and "(fold" not in p.name]
    for m in main:
        if m.id not in placed:
            continue
        mb = _box(m)
        for f in flaps:
            fb = _box(f)
            if f.id in placed or _x_overlap(mb, fb) < 0.9:
                continue
            if f.role == "top" and abs(fb[3] - mb[1]) < TOL:
                side = "top"
            elif f.role == "bottom" and abs(fb[1] - mb[3]) < TOL:
                side = "bottom"
            else:
                continue
            layer = 2 if m.id == pdp.id else 1 if m.id == opposite else 0
            nodes.append(_node(f, m.id, side, layer))
            placed.add(f.id)

    for t in (p for p in panels if p.role == "tuck"):
        tb = _box(t)
        for n in list(nodes):
            nb = n["bbox"]
            if n["side"] in ("top", "bottom") and _x_overlap(nb, tb) >= 0.9:
                if n["side"] == "top" and abs(tb[3] - nb[1]) < TOL:
                    nodes.append(_node(t, n["id"], "top", n["layer"]))
                    break
                if n["side"] == "bottom" and abs(tb[1] - nb[3]) < TOL:
                    nodes.append(_node(t, n["id"], "bottom", n["layer"]))
                    break
    return {"ok": True, "why": "", "nodes": nodes}


def face_of(nodes: list[dict], bbox: list[float]) -> dict | None:
    """The panel a box sits on (by its centre), with the centre in that panel's own coordinates (y up)."""
    cx, cy = (bbox[0] + bbox[2]) / 2, (bbox[1] + bbox[3]) / 2
    for n in nodes:
        x0, y0, x1, y1 = n["bbox"]
        if x0 <= cx <= x1 and y0 <= cy <= y1:
            return {"panel": n["id"], "x": round(cx - (x0 + x1) / 2, 1), "y": round((y0 + y1) / 2 - cy, 1)}
    return None
