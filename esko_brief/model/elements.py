"""Phase 2 data types: logical elements and their parsed contents.

A LogicalElement is one thing a designer would point at ("the ingredient list", "the net weight"). Copies of the
same text (fill/stroke twins, outlined copies, overprints) are ONE element with a `copies` list, so a change is
never listed twice. Every number here comes from text in the artwork or the content sheet, never from an LLM.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from esko_brief.model.pack_model import BBox, PackWarning

Confidence = Literal["RULE", "AI_SUGGESTED", "UNCLASSIFIED"]

KINDS = (
    "net_qty",
    "ingredients",
    "allergen",
    "dietary",
    "claim_badge",
    "claim_text",
    "nutrition_panel_us",
    "nutrition_table_eu",
    "nutrition_strip_eu",
    "marketing_copy",
    "manufacturer",
    "storage",
    "product_name",
    "brand",
    "barcode",
    "logo",
    "mark",
    "photo",
    "decorative",
    "dieline_label",
    "other_text",
    "unclassified",
)


class Copy(BaseModel):
    """One draw call of the element's text (the primary draw or an identical copy)."""

    seqno: int
    role: Literal["primary", "copy"]
    render: str
    visibility: str
    span_ids: list[str]


# ------------------------------------------------------------------------------------------- parsed contents


class Ingredient(BaseModel):
    pos: int
    name: str
    percent: float | None = None
    percent_text: str | None = None
    sub_items: list[Ingredient] = Field(default_factory=list)
    qualifier: str | None = None
    raw: str


class IngredientList(BaseModel):
    prefix: str | None = None
    items: list[Ingredient]
    warnings: list[str] = Field(default_factory=list)


class AllergenInfo(BaseModel):
    contains: list[str] = Field(default_factory=list)
    may_contain: list[str] = Field(default_factory=list)
    raw: str


class Quantity(BaseModel):
    value: float
    unit: str
    system: Literal["metric", "us"]
    raw: str


class NutritionRow(BaseModel):
    nutrient: str | None  # canonical key from rules/nutrients.yaml (None = unknown label)
    label: str  # as printed
    amount: float | None = None
    amount_text: str | None = None
    unit: str | None = None
    unit_implied: bool = False
    percent: float | None = None  # %DV (US) or reference-intake % (EU)
    parent: str | None = None  # for "of which ..." / "Incl. ..." rows
    line_ids: list[str] = Field(default_factory=list)
    bbox: BBox | None = None


class NutritionTable(BaseModel):
    format: Literal["us_fda", "eu", "eu_strip", "unknown"]
    title: str | None = None
    basis: str | None = None  # "per serving", "per 100g", ...
    servings_per_container: float | None = None
    serving_size_text: str | None = None
    serving_size_amount: float | None = None
    serving_size_unit: str | None = None
    rows: list[NutritionRow] = Field(default_factory=list)
    footnote: str | None = None
    unparsed: list[str] = Field(default_factory=list)
    hidden: bool = False

    def row(self, nutrient: str) -> NutritionRow | None:
        return next((r for r in self.rows if r.nutrient == nutrient), None)


# ------------------------------------------------------------------------------------------------ elements


class LogicalElement(BaseModel):
    id: str
    kind: str
    confidence: Confidence
    rule_id: str | None = None
    reason: str = ""
    text: str
    panel_id: str | None = None
    panel_name: str | None = None
    bbox: BBox  # the content itself (text box for text elements)
    union_bbox: BBox  # content plus its background shape; optional, for callouts
    background_graphic_id: str | None = None  # badge / pill / frame behind the text
    ocg_xref: int | None = None
    ocg_name: str | None = None
    visible: bool = True
    visibility: str = "visible"
    block_ids: list[str] = Field(default_factory=list)
    line_ids: list[str] = Field(default_factory=list)
    graphic_ids: list[str] = Field(default_factory=list)
    copies: list[Copy] = Field(default_factory=list)
    font_size: float | None = None
    spec_key: str | None = None  # content-sheet field that confirmed / matches this element
    identified_as: str | None = None  # name of a logo / mark (vision step, AI_SUGGESTED)
    mark_type: str | None = None  # logo | certification_mark | recycling_mark | other
    ingredients: IngredientList | None = None
    nutrition: NutritionTable | None = None
    allergens: AllergenInfo | None = None
    quantities: list[Quantity] = Field(default_factory=list)


class ClassifiedPack(BaseModel):
    pack_sha256: str
    elements: list[LogicalElement]
    warnings: list[PackWarning] = Field(default_factory=list)
    stats: dict[str, float | int | str] = Field(default_factory=dict)

    def warn(self, code: str, message: str, item_ids: list[str] | None = None) -> None:
        self.warnings.append(PackWarning(code=code, message=message, item_ids=item_ids or []))

    def of_kind(self, *kinds: str) -> list[LogicalElement]:
        return [e for e in self.elements if e.kind in kinds]
