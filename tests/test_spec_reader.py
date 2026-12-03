"""Content sheet reader on synthetic workbooks (generic layout detection)."""

import openpyxl
import pdf_factory as F

from esko_brief.spec.spec_reader import read_spec


def test_field_table_sections_and_unknown_label(tmp_path):
    path = F.spec_fields_xlsx(
        tmp_path / "s.xlsx",
        {"Ingredient List": "INGREDIENTS: Water.", "Marketing Copy": "Hello!", "Favourite Colour": "Blue"},
    )
    spec = read_spec(path)
    by = {f.label: f for f in spec.fields}
    assert by["Ingredient List"].key == "ingredients" and by["Ingredient List"].cell == "Sheet A!B3"
    assert by["Ingredient List"].section == "Legal Name & Ingredient Information"
    assert by["Marketing Copy"].key == "marketing_copy"
    assert by["Favourite Colour"].key is None
    assert "SPEC_UNMAPPED_FIELD" in {w.code for w in spec.warnings}


def test_side_by_side_pairs_with_notes(tmp_path):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws["A1"] = "Product Overview"
    ws["A2"], ws["B2"], ws["C2"] = "Brand", "Acme", "Confirm the brand with marketing before release."
    ws["D2"], ws["E2"] = "UPC / Barcode", "0 36000 29145 2"
    ws["A3"], ws["B3"] = "Package Size / Net Weight", "250g"
    ws["D3"], ws["E3"] = "Status", "Draft"
    path = tmp_path / "pairs.xlsx"
    wb.save(path)
    spec = read_spec(path)
    by = {f.key: f for f in spec.fields}
    assert by["brand"].value == "Acme" and by["brand"].note.startswith("Confirm")
    assert by["upc"].value == "0 36000 29145 2" and by["upc"].cell.endswith("E2")
    assert by["net_quantity"].value == "250g"
    assert by["status"].value == "Draft"


def test_nutrient_table_source_vs_derived_and_ambiguous_basis(tmp_path):
    path = F.spec_fields_xlsx(
        tmp_path / "n.xlsx",
        {"Ingredient List": "Water"},
        nutrients=[("Calories", "120", "—"), ("Total Fat", "2g", "3%*"), ("Sodium", "40mg", "2%")],
    )
    spec = read_spec(path)
    by = {n.canonical: n for n in spec.nutrients}
    assert (
        by["energy_kcal"].amount == 120
        and by["energy_kcal"].unit is None
        and by["energy_kcal"].percent is None
    )
    fat = by["total_fat"]
    assert (fat.amount, fat.unit, fat.percent, fat.percent_footnote) == (2, "g", 3, True)
    assert fat.basis_label == "100g" and fat.basis_status == "AMBIGUOUS"
    assert fat.formulas == {"200g": fat.formulas["200g"]} and fat.formulas["200g"].startswith("=")
    codes = {w.code for w in spec.warnings}
    assert {"SPEC_DERIVED_COLUMNS", "SPEC_NUTRIENT_BASIS_AMBIGUOUS"} <= codes
