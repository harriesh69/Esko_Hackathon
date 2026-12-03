"""Content sheet (xlsx) -> SpecModel: normalized fields with their cell, section and notes; nutrient table.

Layouts are detected generically (no fixed cell addresses):
  * section header      a row with one text cell (often merged across columns)
  * field table         a header row "Field | <language> | Notes", then label / value / note rows
  * label/value pairs   a text label followed by its value to the right; the next cell is a note when it is in a
                        column headed "Notes" or reads like a sentence (long text)
  * nutrient table      a header row whose cells are amount bases such as "250g" / "100 ml"; each basis spans an
                        amount column and a %DV column. Columns made of formulas are DERIVED: their formula text is
                        kept as evidence but their values are never used as data.
Labels are mapped to canonical keys by rules/spec_fields.yaml. Unknown labels are kept (key=None) and reported.
"""

from __future__ import annotations

import re
from pathlib import Path

import openpyxl
from openpyxl.utils import get_column_letter
from pydantic import BaseModel, Field

from esko_brief.model.pack_model import PackWarning
from esko_brief.rules_loader import load_rules

BASIS = re.compile(r"^\s*\d+(?:[.,]\d+)?\s*(g|kg|ml|l|oz)\s*$", re.I)
AMOUNT = re.compile(r"^\s*(<?\s*\d+(?:[.,]\d+)?)\s*([a-zA-Zµ%]*)\s*(\*?)\s*$")
NOTE_MIN_LEN = 30


class SpecField(BaseModel):
    key: str | None
    label: str
    value: str
    note: str | None = None
    cell: str
    section: str | None = None
    artwork_kind: str | None = None
    compare: str = "none"
    strip_prefix: str | None = None


class SpecNutrient(BaseModel):
    name: str
    canonical: str | None
    amount: float | None
    amount_text: str
    unit: str | None
    percent: float | None = None
    percent_text: str | None = None
    percent_footnote: bool = False
    basis_label: str
    basis_status: str = "AS_LABELLED"  # AS_LABELLED | AMBIGUOUS
    cell: str
    formulas: dict[str, str] = Field(default_factory=dict)  # derived basis -> formula text (evidence only)


class SpecModel(BaseModel):
    path: str
    sheet: str
    fields: list[SpecField] = Field(default_factory=list)
    nutrients: list[SpecNutrient] = Field(default_factory=list)
    nutrient_section: str | None = None
    warnings: list[PackWarning] = Field(default_factory=list)

    def get(self, key: str) -> SpecField | None:
        return next((f for f in self.fields if f.key == key), None)

    def warn(self, code: str, message: str, ids: list[str] | None = None) -> None:
        self.warnings.append(PackWarning(code=code, message=message, item_ids=ids or []))


def _map_label(label: str, cfg: dict) -> dict | None:
    for f in cfg["fields"]:
        if any(re.search(p, label.strip(), re.I) for p in f["patterns"]):
            return f
    return None


def _text(v) -> str | None:
    if v is None:
        return None
    s = str(v).strip()
    return s or None


def _is_noteish(text: str) -> bool:
    return len(text) >= NOTE_MIN_LEN or text.rstrip().endswith((".", "?", "—"))


def _num(text: str) -> float | None:
    try:
        return float(text.replace(",", ".").replace("<", "").strip())
    except ValueError:
        return None


def read_spec(path: str | Path) -> SpecModel:
    cfg = load_rules("spec_fields.yaml")
    wb_f = openpyxl.load_workbook(path, data_only=False)  # formulas
    ws = wb_f.worksheets[0]
    spec = SpecModel(path=str(path), sheet=ws.title)
    if len(wb_f.worksheets) > 1:
        spec.warn("SPEC_MULTIPLE_SHEETS", f"{len(wb_f.worksheets)} sheets; only '{ws.title}' is read")

    merged_starts = {(r.min_row, r.min_col): r for r in ws.merged_cells.ranges}
    note_cols: set[int] = set()
    for row in ws.iter_rows():
        for c in row:
            if isinstance(c.value, str) and c.value.strip().lower() == "notes":
                note_cols.add(c.column)

    section: str | None = None
    in_field_table = False
    nutrient_header: dict[int, str] | None = None  # amount column -> basis label
    nutrient_derived: set[int] = set()

    for row in ws.iter_rows():
        cells = [c for c in row if _text(c.value) is not None]
        if not cells:
            nutrient_header = None
            continue
        first = cells[0]
        texts = [_text(c.value) for c in cells]

        # nutrient table header: >= 2 cells that are amount bases
        bases = [(c.column, _text(c.value)) for c in cells if BASIS.match(_text(c.value) or "")]
        if len(bases) >= 2:
            nutrient_header = dict(bases)
            spec.nutrient_section = section
            continue

        # section header: a single text cell (merged or alone in the row)
        if (
            len(cells) == 1
            and not isinstance(first.value, int | float)
            and ((first.row, first.column) in merged_starts or first.column == 1)
        ):
            section = texts[0]
            in_field_table = False
            nutrient_header = None
            continue

        # field-table header
        if texts[0].lower() == "field" and len(texts) >= 2:
            in_field_table = True
            continue

        if nutrient_header:
            _read_nutrient_row(spec, ws, row, first, nutrient_header, nutrient_derived)
            continue

        # label/value pairs, left to right
        i = 0
        row_cells = [c for c in row]
        while i < len(row_cells):
            c = row_cells[i]
            label = _text(c.value)
            if label is None or isinstance(c.value, int | float):
                i += 1
                continue
            j = i + 1
            while j < len(row_cells) and _text(row_cells[j].value) is None:
                j += 1
            if j >= len(row_cells):
                break
            vcell = row_cells[j]
            value = _text(vcell.value)
            note = None
            k = j + 1
            if k < len(row_cells):
                ncell = row_cells[k]
                ntext = _text(ncell.value)
                if ntext and (
                    ncell.column in note_cols or (in_field_table and k == j + 1) or _is_noteish(ntext)
                ):
                    note = ntext
                    k += 1
            mapping = _map_label(label, cfg)
            spec.fields.append(
                SpecField(
                    key=mapping["key"] if mapping else None,
                    label=label,
                    value=value,
                    note=note,
                    cell=f"{ws.title}!{vcell.coordinate}",
                    section=section,
                    artwork_kind=mapping.get("artwork_kind") if mapping else None,
                    compare=mapping.get("compare", "none") if mapping else "none",
                    strip_prefix=mapping.get("strip_prefix") if mapping else None,
                )
            )
            if mapping is None:
                spec.warn(
                    "SPEC_UNMAPPED_FIELD",
                    f"label '{label}' ({vcell.coordinate}) matches no rule in rules/spec_fields.yaml",
                    [vcell.coordinate],
                )
            i = k

    keys = [f.key for f in spec.fields if f.key]
    for k in {k for k in keys if keys.count(k) > 1}:
        cells = [f.cell for f in spec.fields if f.key == k]
        spec.warn("SPEC_DUPLICATE_FIELD", f"field '{k}' appears {len(cells)} times; the first is used", cells)
    if nutrient_derived:
        cols = ", ".join(get_column_letter(c) for c in sorted(nutrient_derived))
        spec.warn(
            "SPEC_DERIVED_COLUMNS",
            f"nutrient columns {cols} are formulas; kept as evidence, not used as data",
        )
    if spec.nutrients and spec.nutrients[0].basis_status == "AMBIGUOUS":
        spec.warn(
            "SPEC_NUTRIENT_BASIS_AMBIGUOUS",
            f"nutrient section '{spec.nutrient_section}' and its column basis '{spec.nutrients[0].basis_label}' "
            f"disagree; values are compared as printed but the basis is not trusted",
        )
    return spec


def _read_nutrient_row(spec: SpecModel, ws, row, first, header: dict[int, str], derived: set[int]) -> None:
    name = _text(first.value)
    if not name or name.lower().startswith("nutrient"):
        return
    by_col = {c.column: c for c in row}
    source_basis, formulas = None, {}
    for col, basis in sorted(header.items()):
        amt, pct = by_col.get(col), by_col.get(col + 1)
        is_formula = isinstance(amt.value, str) and amt.value.startswith("=") if amt is not None else False
        if is_formula:
            derived.add(col)
            formulas[basis] = amt.value
            continue
        if source_basis is None and amt is not None and _text(amt.value) is not None:
            source_basis = (basis, amt, pct)
    if source_basis is None:
        spec.warn("SPEC_NUTRIENT_NO_VALUE", f"nutrient '{name}' has no source value", [first.coordinate])
        return
    basis, amt, pct = source_basis
    from esko_brief.model.parsers.nutrition import canonical_nutrient  # local import: avoids a cycle

    amount_text = _text(amt.value) or ""
    m = AMOUNT.match(amount_text)
    pct_text = _text(pct.value) if pct is not None else None
    pm = AMOUNT.match(pct_text) if pct_text and pct_text not in ("—", "-") else None
    section_says_serving = bool(
        spec.nutrient_section and re.search(r"per serving", spec.nutrient_section, re.I)
    )
    spec.nutrients.append(
        SpecNutrient(
            name=name,
            canonical=canonical_nutrient(name),
            amount=_num(m.group(1)) if m else None,
            amount_text=amount_text,
            unit=(m.group(2) or None) if m else None,
            percent=_num(pm.group(1)) if pm else None,
            percent_text=pct_text,
            percent_footnote=bool(pm and pm.group(3)),
            basis_label=basis,
            basis_status="AMBIGUOUS" if section_says_serving and BASIS.match(basis) else "AS_LABELLED",
            cell=f"{ws.title}!{amt.coordinate}",
            formulas=formulas,
        )
    )


def find_labeled_value(path: str | Path, label_regex: str) -> str | None:
    """Value of the first non-empty cell to the right of the first cell whose text matches label_regex."""
    wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
    try:
        for ws in wb.worksheets:
            for row in ws.iter_rows():
                for i, cell in enumerate(row):
                    if isinstance(cell.value, str) and re.search(label_regex, cell.value, re.I):
                        for nxt in row[i + 1 :]:
                            if nxt.value not in (None, ""):
                                return str(nxt.value).strip()
    finally:
        wb.close()
    return None
