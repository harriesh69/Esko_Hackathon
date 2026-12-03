"""Barcode: locate, decode, normalize, check digit, compare with the content sheet."""

import pdf_factory as F
import pytest

from esko_brief.extract.barcode import gtin_check_digit_ok, normalize_gtin
from esko_brief.pipeline.build_pack import build_pack_model

DIGITS = "036000291452"


@pytest.mark.parametrize(
    "digits,ok",
    [
        ("036000291452", True),
        ("036000291453", False),
        ("4006381333931", True),
        ("96385074", True),
        ("12", False),
    ],
)
def test_check_digit(digits, ok):
    assert gtin_check_digit_ok(digits) is ok


def test_normalize():
    assert normalize_gtin("EAN13", "0036000291452") == ("036000291452", "0036000291452")
    assert normalize_gtin("UPCA", "036000291452") == ("036000291452", "0036000291452")
    assert normalize_gtin("EAN13", "4006381333931") == (None, "4006381333931")


def test_decode_from_barcode_layer_and_match_spec(tmp_path):
    spec = F.spec_xlsx(tmp_path / "spec.xlsx", "0 36000 29145 2")
    model, _, _ = build_pack_model(F.barcode_pdf(tmp_path / "bc.pdf"), spec)
    bc = model.barcode
    assert bc.region_source == "barcode_layer"
    assert bc.upc_a == DIGITS and bc.check_digit_ok
    assert bc.matches_spec is True


def test_page_scan_fallback_and_spec_mismatch(tmp_path):
    spec = F.spec_xlsx(tmp_path / "spec.xlsx", "1 23456 78901 2")
    model, _, _ = build_pack_model(F.barcode_pdf(tmp_path / "bc.pdf", with_layer=False), spec)
    assert model.barcode.region_source == "page_scan"
    assert model.barcode.upc_a == DIGITS
    assert model.barcode.matches_spec is False
    assert "BARCODE_SPEC_MISMATCH" in model.warning_codes()


def test_no_barcode(tmp_path):
    model, _, _ = build_pack_model(F.plain_text_pdf(tmp_path / "plain.pdf"))
    assert not model.barcode.found
    assert "BARCODE_NOT_FOUND" in model.warning_codes()
