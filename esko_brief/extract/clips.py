"""Clipping boxes of placed images, read from the content stream.

PyMuPDF reports an image's full placement rectangle even when a clip path shows only part of it (a photo clipped
to a circle, a bleed-over background). This walks the page content and every Form XObject, tracking the graphics
state: the current transformation matrix, `W`/`W*` clip paths and Form `/BBox` clips. For each image placement it
returns the placement box and the clip box, both in PyMuPDF page coordinates, in draw order.

Boxes are axis-aligned bounding boxes (Bezier control points included), so a circular clip yields the circle's
bounding square. That is a safe over-estimate.
"""

from __future__ import annotations

from dataclasses import dataclass

import pikepdf
import pymupdf

from esko_brief.model.pack_model import BBox

PAINT_OPS = {"n", "f", "F", "f*", "S", "s", "B", "B*", "b", "b*"}
MAX_FORM_DEPTH = 20


@dataclass
class ImagePlacement:
    bbox: BBox  # full placement box
    clip: BBox | None  # intersection of the active clips (None = unclipped)


def _mul(a: tuple, b: tuple) -> tuple:
    """Matrix product a x b for PDF [a b c d e f] matrices (apply a first, then b)."""
    return (
        a[0] * b[0] + a[1] * b[2],
        a[0] * b[1] + a[1] * b[3],
        a[2] * b[0] + a[3] * b[2],
        a[2] * b[1] + a[3] * b[3],
        a[4] * b[0] + a[5] * b[2] + b[4],
        a[4] * b[1] + a[5] * b[3] + b[5],
    )


def _apply(m: tuple, x: float, y: float) -> tuple[float, float]:
    return x * m[0] + y * m[2] + m[4], x * m[1] + y * m[3] + m[5]


def _box(points: list[tuple[float, float]]) -> BBox:
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    return min(xs), min(ys), max(xs), max(ys)


def _intersect(a: BBox | None, b: BBox) -> BBox:
    if a is None:
        return b
    return max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])


def image_placements(pdf: pikepdf.Pdf, to_page: pymupdf.Matrix, page_index: int = 0) -> list[ImagePlacement]:
    """`to_page` is page.transformation_matrix (PDF user space -> PyMuPDF page coordinates)."""
    out: list[ImagePlacement] = []
    page = pdf.pages[page_index]

    def page_box(b: BBox) -> BBox:
        r = pymupdf.Rect(b) * to_page
        r.normalize()
        return tuple(round(v, 2) for v in r)

    def run(owner, resources, ctm: tuple, clip: BBox | None, depth: int) -> None:
        if depth > MAX_FORM_DEPTH:
            return
        xobjects = resources.get("/XObject", {}) if resources is not None else {}
        stack: list[tuple[tuple, BBox | None]] = []
        path: list[tuple[float, float]] = []
        pending_clip = False
        for instr in pikepdf.parse_content_stream(owner):
            op = str(instr.operator)
            args = instr.operands
            if op == "q":
                stack.append((ctm, clip))
            elif op == "Q":
                if stack:
                    ctm, clip = stack.pop()
            elif op == "cm":
                ctm = _mul(tuple(float(v) for v in args), ctm)
            elif op in ("m", "l"):
                path.append(_apply(ctm, float(args[0]), float(args[1])))
            elif op in ("c", "v", "y"):
                nums = [float(v) for v in args]
                path.extend(_apply(ctm, nums[i], nums[i + 1]) for i in range(0, len(nums), 2))
            elif op == "re":
                x, y, w, h = (float(v) for v in args)
                path.extend(
                    _apply(ctm, px, py) for px, py in ((x, y), (x + w, y), (x + w, y + h), (x, y + h))
                )
            elif op in ("W", "W*"):
                pending_clip = True
            elif op in PAINT_OPS:
                if pending_clip and path:
                    clip = _intersect(clip, _box(path))
                pending_clip = False
                path = []
            elif op == "Do":
                xobj = xobjects.get(args[0])
                if xobj is None:
                    continue
                subtype = xobj.get("/Subtype")
                if subtype == "/Image":
                    corners = [_apply(ctm, x, y) for x, y in ((0, 0), (1, 0), (1, 1), (0, 1))]
                    out.append(
                        ImagePlacement(page_box(_box(corners)), page_box(clip) if clip is not None else None)
                    )
                elif subtype == "/Form":
                    matrix = tuple(float(v) for v in xobj.get("/Matrix", [1, 0, 0, 1, 0, 0]))
                    form_ctm = _mul(matrix, ctm)
                    form_clip = clip
                    if "/BBox" in xobj:
                        x0, y0, x1, y1 = (float(v) for v in xobj.BBox)
                        pts = [_apply(form_ctm, x, y) for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))]
                        form_clip = _intersect(clip, _box(pts))
                    run(xobj, xobj.get("/Resources", resources), form_ctm, form_clip, depth + 1)

    run(page.obj, page.obj.get("/Resources"), (1.0, 0.0, 0.0, 1.0, 0.0, 0.0), None, 0)
    return out
