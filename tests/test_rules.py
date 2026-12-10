import pytest

from app.pipeline.pdf_text import read_pdf
from app.profiles.lidl_allteq import rules
from app.profiles.lidl_allteq.rules import normalize_store_code

from .conftest import pdf_bytes, truth

ORDER_FILES = ["fake_de_hsm.pdf", "fake_fi_service.pdf", "fake_fi_unknown_supplier.pdf", "fake_fi_store_missing.pdf"]
FIELDS = ["order_number", "order_date", "store_code", "supplier_name", "contact_name", "lin", "item_number", "remark"]


@pytest.mark.parametrize("name", ORDER_FILES)
def test_rule_reader_reads_fake_orders(name):
    res = rules.read(read_pdf(pdf_bytes(name)))
    expected = truth(name)["expected"]
    for field in FIELDS:
        assert res.fields.get(field) == expected[field], field
    assert res.fields.get("serial_number", "") == expected["serial_number"]
    assert res.notes == []


def test_language_detection():
    assert rules.read(read_pdf(pdf_bytes("fake_de_hsm.pdf"))).fields["document_language"] == "de"
    assert rules.read(read_pdf(pdf_bytes("fake_fi_service.pdf"))).fields["document_language"] == "fi"


def test_device_model_spans_two_lines():
    res = rules.read(read_pdf(pdf_bytes("fake_fi_service.pdf")))
    assert res.fields["device_model"] == "Kassapöytä 2100, vasen, sininen"
    assert res.fields["serial_number"] == "171-000000-10-002"  # glued "Sarjanum171-..." label


def test_evidence_is_recorded():
    res = rules.read(read_pdf(pdf_bytes("fake_de_hsm.pdf")))
    assert "Bestellung 2009990101" in res.evidence["order_number"]
    assert res.evidence["store_code"].startswith("FI9001")


def test_unknown_document():
    res = rules.read(read_pdf(pdf_bytes("not_an_order.pdf")))
    assert res.notes[0]["code"] == "unknown_document"


@pytest.mark.parametrize(
    "raw,expected",
    [("FI0267", "FI0267"), ("FI257", "FI0257"), ("Fi0228", "FI0228"), ("FIL0267", "FI0267"), ("", "")],
)
def test_normalize_store_code(raw, expected):
    assert normalize_store_code(raw) == expected
