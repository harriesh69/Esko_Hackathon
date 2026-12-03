"""PackModel: everything Phase 1 knows about one artwork page.

Coordinates are PDF points with a top-left origin (PyMuPDF page coordinates).
Every uncertainty is recorded as a PackWarning (code, message, item ids). Nothing is guessed silently.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

BBox = tuple[float, float, float, float]

LayerRole = Literal["artwork", "cut", "crease", "glue", "barcode_area", "structural"]
Visibility = Literal["visible", "hidden", "partially_hidden", "covered_by_outline_copy"]
RenderCheck = Literal["confirmed", "disagrees", "not_checked"]
PanelRole = Literal["main", "top", "bottom", "tuck", "glue", "other", "whole_page"]


class PackWarning(BaseModel):
    code: str
    message: str
    item_ids: list[str] = Field(default_factory=list)


class OCGInfo(BaseModel):
    """One optional content group, identified by its xref (names are not unique)."""

    xref: int
    name: str
    in_ui_order: bool
    ui_parent_xref: int | None = None
    default_on: bool = True
    role: LayerRole
    role_source: Literal["rule", "ancestor", "default"]
    # From the pikepdf walk of /OC marked content (innermost OCG of each operator)
    walk_paint_ops: int = 0
    walk_text_ops: int = 0
    walk_image_ops: int = 0
    # From the PyMuPDF toggle attribution (innermost OCG of each extracted item)
    drawings: int = 0
    spans: int = 0
    images: int = 0
    nested_items: int = 0  # items inside this OCG whose innermost OCG is a child group
    attribution_ok: bool = True


class OCRef(BaseModel):
    """Layer attribution carried by every span / drawing / image."""

    ocg_xref: int | None = None
    ocg_name: str | None = None
    ocg_chain: list[int] = Field(default_factory=list)  # outer -> inner
    layer_role: LayerRole = "artwork"


class Glyph(BaseModel):
    c: str
    origin: tuple[float, float]
    bbox: BBox


class Span(OCRef):
    id: str
    seqno: int
    render: Literal["fill", "stroke", "fill+stroke", "invisible"]
    text: str
    font: str
    size: float
    color: tuple[float, ...]
    dir: tuple[float, float]
    bbox: BBox
    chars: list[Glyph]
    off_page: bool = False
    duplicate_of: str | None = None
    panel_id: str | None = None
    visibility: Visibility = "visible"
    coverage: float = 0.0
    occluded_by: list[str] = Field(default_factory=list)
    render_check: RenderCheck = "not_checked"


class Drawing(OCRef):
    id: str
    seqno: int
    kind: str  # "f" fill, "s" stroke, "fs" fill+stroke
    rect: BBox
    fill: tuple[float, ...] | None = None
    color: tuple[float, ...] | None = None
    fill_opacity: float | None = None
    n_items: int = 0
    is_rect: bool = False


class ImageItem(OCRef):
    id: str
    seqno: int
    bbox: BBox  # full placement box
    clip_bbox: BBox | None = None  # active clip paths (None = unclipped or unknown)


class TextLine(BaseModel):
    id: str
    text: str
    raw_text: str
    span_ids: list[str]
    bbox: BBox
    font_size: float
    color: tuple[float, ...]
    is_curved: bool = False
    ocg_xref: int | None = None
    layer_role: LayerRole = "artwork"
    panel_id: str | None = None
    visible: bool = True
    seqno_min: int = 0


class TextBlock(BaseModel):
    id: str
    text: str
    line_ids: list[str]
    bbox: BBox
    panel_id: str | None = None
    panel_overlap: list[tuple[str, float]] = Field(default_factory=list)
    font_size: float
    color: tuple[float, ...]
    seqno_min: int
    seqno_max: int
    is_curved: bool = False
    ocg_xref: int | None = None
    ocg_name: str | None = None
    layer_role: LayerRole = "artwork"
    dieline_kind: str | None = None
    visible: bool = True
    visibility: Visibility = "visible"
    coverage: float = 0.0
    occluded_by: list[str] = Field(default_factory=list)
    render_check: RenderCheck = "not_checked"
    geometric_visibility: Visibility | None = None  # set when the render check changed the result
    render_visible_fraction: float | None = None  # share of glyphs whose removal changes the rendering


class RenderCheckRow(BaseModel):
    """One row of the geometric-vs-render agreement table (Phase 1 step B)."""

    block_id: str
    text: str
    reason: str  # why the block was checked
    geometric: Visibility
    render_visible_fraction: float | None
    final: Visibility
    render_check: RenderCheck
    text_blocks_made_invisible: int = 0


class Panel(BaseModel):
    id: str
    name: str
    role: PanelRole
    is_pdp: bool = False
    polygon: list[tuple[float, float]]
    bbox: BBox
    area: float
    dieline_labels: list[str] = Field(default_factory=list)


class GraphicRegion(BaseModel):
    """A cluster of artwork drawings / images (logo, mark, frame, photo) for Phase 2 classification."""

    id: str
    bbox: BBox
    panel_id: str | None = None
    panel_overlap: list[tuple[str, float]] = Field(default_factory=list)  # set when it spans panels
    drawing_ids: list[str] = Field(default_factory=list)
    image_ids: list[str] = Field(default_factory=list)
    block_ids_inside: list[str] = Field(default_factory=list)
    fill_colors: list[tuple[float, ...]] = Field(default_factory=list)


class BarcodeInfo(BaseModel):
    found: bool = False
    region: BBox | None = None
    region_source: Literal["barcode_layer", "page_scan", "none"] = "none"
    symbology: str | None = None
    raw_text: str | None = None
    upc_a: str | None = None
    gtin13: str | None = None
    check_digit_ok: bool | None = None
    printed_digits: str | None = None
    spec_value: str | None = None
    matches_spec: bool | None = None
    dpi: int | None = None


class Element(BaseModel):
    """CLAUDE.md data contract. `kind` is filled by Phase 2; Phase 1 only marks dieline labels."""

    id: str
    kind: str
    text: str
    panel: str | None
    bbox: BBox
    layer: str | None
    ocg_xref: int | None
    visible: bool
    font_size: float


class SourceInfo(BaseModel):
    path: str
    sha256: str
    page_count: int
    page_width: float
    page_height: float
    creator: str = ""
    producer: str = ""


class PackModel(BaseModel):
    source: SourceInfo
    ocgs: list[OCGInfo] = Field(default_factory=list)
    panels: list[Panel] = Field(default_factory=list)
    blocks: list[TextBlock] = Field(default_factory=list)
    lines: list[TextLine] = Field(default_factory=list)
    graphics: list[GraphicRegion] = Field(default_factory=list)
    images: list[ImageItem] = Field(default_factory=list)
    barcode: BarcodeInfo = Field(default_factory=BarcodeInfo)
    elements: list[Element] = Field(default_factory=list)
    render_checks: list[RenderCheckRow] = Field(default_factory=list)
    warnings: list[PackWarning] = Field(default_factory=list)
    stats: dict[str, float | int | str] = Field(default_factory=dict)

    def warn(self, code: str, message: str, item_ids: list[str] | None = None) -> None:
        self.warnings.append(PackWarning(code=code, message=message, item_ids=item_ids or []))

    def warning_codes(self) -> set[str]:
        return {w.code for w in self.warnings}

    def panel(self, panel_id: str | None) -> Panel | None:
        return next((p for p in self.panels if p.id == panel_id), None)


class DebugData(BaseModel):
    """Large raw data kept out of pack_model.json."""

    spans: list[Span] = Field(default_factory=list)
    drawings: list[Drawing] = Field(default_factory=list)
