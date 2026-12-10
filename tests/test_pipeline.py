from app.profiles.lidl_allteq import process
from app.profiles.lidl_allteq.output import clean_body, csv_row, render, render_lines, to_csv

from .conftest import FakeModel, pdf_bytes


def codes(result):
    return [r["code"] for r in result.reasons]


def test_hsm_order_gets_hsm_payer(fake_settings, fake_customers):
    r = process(pdf_bytes("fake_de_hsm.pdf"), fake_settings, fake_customers, True)
    assert r.status == "ready", r.reasons
    assert r.output["CustomerSubscriberId"] == 91001
    assert r.output["CustomerPayerId"] == 90001
    assert r.output["YourReference"] == "2009990101"
    assert r.fields["manufacturer"] == "HSM GmbH + Co. KG"


def test_own_company_order_uses_default_payer(fake_settings, fake_customers):
    r = process(pdf_bytes("fake_fi_service.pdf"), fake_settings, fake_customers, True)
    assert r.status == "ready", r.reasons
    assert r.output["CustomerPayerId"] is None
    assert "CustomerPayerId" not in clean_body(r.output)


def test_unknown_supplier_needs_review(fake_settings, fake_customers):
    r = process(pdf_bytes("fake_fi_unknown_supplier.pdf"), fake_settings, fake_customers, True)
    assert r.status == "review"
    assert "unknown_supplier" in codes(r)


def test_store_missing_needs_review(fake_settings, fake_customers):
    r = process(pdf_bytes("fake_fi_store_missing.pdf"), fake_settings, fake_customers, True)
    assert "store_not_found" in codes(r)


def test_no_customer_list(fake_settings):
    r = process(pdf_bytes("fake_fi_service.pdf"), fake_settings, lambda c: None, False)
    assert "no_customer_list" in codes(r)


def test_payer_rules_missing(fake_customers):
    from app.settings_store import DEFAULTS

    r = process(pdf_bytes("fake_fi_service.pdf"), dict(DEFAULTS), fake_customers, True)
    assert "payer_rules_missing" in codes(r)


def test_unknown_document_is_review(fake_settings, fake_customers):
    r = process(pdf_bytes("not_an_order.pdf"), fake_settings, fake_customers, True)
    assert r.status == "review"
    assert codes(r) == ["unknown_document"]


def test_title_and_description(fake_settings, fake_customers):
    r = process(pdf_bytes("fake_de_hsm.pdf"), fake_settings, fake_customers, True)
    assert r.output["Title"].startswith("FI9001 Lidl Helsinki Esimerkki / ")
    assert r.output["Description"].startswith("03.03.2026 FIL9001 2009990101 Testi Henkilö - Paalain")
    assert "LIN: 1009990101" in r.output["AdditionalInformation"]
    assert r.output["ContactPersons"][0]["Email"] == "testi.henkilo@example.com"


def test_ai_agreeing_keeps_ready_and_sets_short_fault(fake_settings, fake_customers):
    model = FakeModel({"order_number": "2009990101", "store_code": "FI9001"})
    r = process(pdf_bytes("fake_de_hsm.pdf"), fake_settings, fake_customers, True, model=model)
    assert model.calls == 1
    assert r.status == "ready", r.reasons
    assert r.output["Title"] == "FI9001 Lidl Helsinki Esimerkki / laite rikki"
    assert r.sources["order_number"] == "both"
    assert r.ai_meta["model"] == "fake:model"


def test_ai_disagreement_flags_review(fake_settings, fake_customers):
    model = FakeModel({"order_number": "2009990199"})
    r = process(pdf_bytes("fake_de_hsm.pdf"), fake_settings, fake_customers, True, model=model)
    assert r.status == "review"
    assert "ai_disagrees" in codes(r)
    assert r.fields["order_number"] == "2009990101"  # rule value kept
    assert r.disagreements[0]["ai"] == "2009990199"


def test_ai_failure_falls_back_to_rules(fake_settings, fake_customers):
    r = process(pdf_bytes("fake_fi_service.pdf"), fake_settings, fake_customers, True, model=FakeModel(fail=True))
    assert "ai_failed" in codes(r)
    assert r.fields["order_number"] == "2009990102"


def test_ai_uncertain_critical_field(fake_settings, fake_customers):
    model = FakeModel({"uncertain_fields": ["store_code", "remark"]})
    r = process(pdf_bytes("fake_fi_service.pdf"), fake_settings, fake_customers, True, model=model)
    assert "ai_uncertain" in codes(r)


def test_render_helpers():
    assert render("{a} - {b}", {"a": "x", "b": ""}) == "x"
    assert render("{a} / {b}", {"a": "x"}) == "x"
    assert render_lines("A: {a}\nB: {b}\nfixed", {"a": "1", "b": ""}) == "A: 1\nfixed"


def test_csv_has_bom_and_semicolon(fake_settings, fake_customers):
    r = process(pdf_bytes("fake_de_hsm.pdf"), fake_settings, fake_customers, True)
    data = to_csv([csv_row({"status": r.status, "review_reasons": "", "store_name": "x", "fields": r.fields,
                            "output": r.output})], ";")
    text = data.decode("utf-8")
    assert text.startswith("﻿")
    assert "order_number;order_date;status" in text
    assert "2009990101" in text
