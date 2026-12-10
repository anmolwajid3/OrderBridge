import json
from pathlib import Path

import pytest

from app.customers import CustomerImportError, parse_customer_file
from app.i18n import reason_text, translate
from app.llm.client import LLMError, parse_json_answer
from app.pipeline.merge import merge, same

from .conftest import FIXTURES, ROOT


def test_customer_xlsx_skips_translation_row():
    rows = parse_customer_file("c.xlsx", (FIXTURES / "customers_fake.xlsx").read_bytes())
    assert [r["code"] for r in rows] == ["FI9001", "FI9002", "FI9003"]
    assert rows[0]["erp_id"] == 91001
    assert rows[0]["postal_code"] == "00100"
    assert rows[0]["payer_id"] == 90000


def test_customer_csv():
    data = "Tunnus;Nimi;Osoite;Postinumero\n123;FI0001 Lidl Testi;Tie 1;100\n".encode("utf-8")
    rows = parse_customer_file("c.csv", data)
    assert rows[0]["code"] == "FI0001" and rows[0]["postal_code"] == "00100"


def test_customer_bad_file():
    with pytest.raises(CustomerImportError):
        parse_customer_file("c.txt", b"foo;bar\n1;2\n")
    with pytest.raises(CustomerImportError):
        parse_customer_file("c.pdf", b"%PDF")


def test_i18n_catalogs_have_same_keys():
    fi = json.loads((ROOT / "app/i18n/fi.json").read_text(encoding="utf-8"))
    en = json.loads((ROOT / "app/i18n/en.json").read_text(encoding="utf-8"))
    assert set(fi) == set(en)
    for key in fi:  # same placeholders in both languages
        import string

        f_ph = {n for _, n, _, _ in string.Formatter().parse(fi[key]) if n}
        e_ph = {n for _, n, _, _ in string.Formatter().parse(en[key]) if n}
        assert f_ph == e_ph, key


def test_reason_text_translates_field_names():
    r = {"code": "missing_field", "params": {"field": "order_number"}}
    assert reason_text("fi", r) == "Tilausnumero puuttuu."
    assert reason_text("en", r) == "Order number is missing."
    assert translate("en", "does.not.exist") == "does.not.exist"


@pytest.mark.parametrize(
    "text",
    ['{"a": 1}', '```json\n{"a": 1}\n```', 'Here you go: {"a": 1} thanks'],
)
def test_parse_json_answer(text):
    assert parse_json_answer(text) == {"a": 1}


def test_parse_json_answer_rejects_garbage():
    with pytest.raises(LLMError):
        parse_json_answer("no json here")


def test_merge_rules():
    res = merge({"order_number": "123", "remark": "x"}, {"order_number": "124", "short_fault": "s", "lin": "9"},
                fixed=["order_number", "lin"], free=["remark"], ai_owned=["short_fault"], critical=["order_number"])
    assert res.fields["order_number"] == "123"
    assert res.disagreements == [{"field": "order_number", "rules": "123", "ai": "124"}]
    assert res.fields["short_fault"] == "s"
    assert res.fields["lin"] == "9" and res.sources["lin"] == "ai"
    assert same("HSM GmbH + Co. KG", "HSM GmbH + Co KG")
    assert same("Määttä", "Maatta")


def test_private_data_guard():
    import importlib.util

    spec = importlib.util.spec_from_file_location("guard", ROOT / "scripts" / "check_private_data.py")
    guard = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(guard)
    assert guard.problems_for("orders/PO123.PDF")
    assert guard.problems_for("private_data/customers.xlsx")
    assert guard.problems_for(".env")
    assert not guard.problems_for("tests/fixtures/orders/fake_de_hsm.pdf")
    assert not guard.problems_for(".env.example")
    assert not guard.problems_for("private_data/README.md")
