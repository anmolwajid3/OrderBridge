import json
import re

from .conftest import FIXTURES, csrf_of, pdf_bytes


def upload(client, name):
    token = csrf_of(client)
    r = client.post(
        "/orders/upload",
        data={"csrf_token": token},
        files=[("files", (name, pdf_bytes(name), "application/pdf"))],
        headers={"Accept": "application/json"},
    )
    assert r.status_code == 200, r.text
    return r.json()


def setup_workspace(client):
    token = csrf_of(client)
    with open(FIXTURES / "customers_fake.xlsx", "rb") as fh:
        r = client.post("/settings/customers", data={"csrf_token": token},
                        files={"file": ("customers_fake.xlsx", fh.read())})
    assert r.status_code == 200
    with open(FIXTURES / "settings_fake.json", "rb") as fh:
        r = client.post("/settings/import", data={"csrf_token": token}, files={"file": ("s.json", fh.read())})
    assert r.status_code == 200


def test_pages_render(app_client):
    for path in ["/orders", "/summary", "/settings", "/users", "/audit", "/account"]:
        r = app_client.get(path)
        assert r.status_code == 200, path
        assert "OrderBridge" in r.text


def test_csrf_required(app_client):
    r = app_client.post("/orders/upload", files=[("files", ("a.pdf", b"%PDF-1.4", "application/pdf"))])
    assert r.status_code == 403


def test_full_flow(app_client):
    setup_workspace(app_client)
    result = upload(app_client, "fake_de_hsm.pdf")
    assert result["errors"] == []
    order_id = result["created"][0]

    r = app_client.get(f"/orders/{order_id}")
    assert r.status_code == 200
    assert "2009990101" in r.text
    assert "pill-ready" in r.text

    body = app_client.get(f"/orders/{order_id}/json").json()
    assert body["CustomerSubscriberId"] == 91001
    assert body["CustomerPayerId"] == 90001
    assert "CompanyId" not in body  # placeholders are left out

    csv = app_client.get(f"/orders/{order_id}/csv").content.decode("utf-8")
    assert "2009990101" in csv

    token = csrf_of(app_client)
    r = app_client.post(f"/orders/{order_id}/save", data={
        "csrf_token": token, "Title": "Muokattu otsikko", "Description": body["Description"],
        "YourReference": "2009990101", "AdditionalInformation": body["AdditionalInformation"],
        "CustomerSubscriberId": "91001", "CustomerPayerId": "90001",
        "contact_name": "Testi Henkilö", "contact_phone": "", "contact_email": "", "action": "save"})
    assert r.status_code == 200
    assert app_client.get(f"/orders/{order_id}/json").json()["Title"] == "Muokattu otsikko"

    r = app_client.post(f"/orders/{order_id}/entered", data={"csrf_token": token})
    assert "pill-entered" in app_client.get(f"/orders/{order_id}").text

    audit = app_client.get("/audit").text
    assert "muokkasi kenttiä" in audit or "edited fields" in audit


def test_duplicate_is_flagged(app_client):
    setup_workspace(app_client)
    upload(app_client, "fake_fi_service.pdf")
    second = upload(app_client, "fake_fi_service.pdf")["created"][0]
    page = app_client.get(f"/orders/{second}").text
    assert "pill-review" in page
    assert "2009990102" in page


def test_review_and_mark_checked(app_client):
    setup_workspace(app_client)
    order_id = upload(app_client, "fake_fi_unknown_supplier.pdf")["created"][0]
    page = app_client.get(f"/orders/{order_id}").text
    assert "Tuntematon Yritys Oy" in page and "pill-review" in page
    token = csrf_of(app_client)
    body = app_client.get(f"/orders/{order_id}/json").json()
    app_client.post(f"/orders/{order_id}/save", data={"csrf_token": token, "Title": body["Title"],
                                                      "action": "save_checked"})
    assert "pill-ready" in app_client.get(f"/orders/{order_id}").text


def test_non_pdf_rejected(app_client):
    token = csrf_of(app_client)
    r = app_client.post("/orders/upload", data={"csrf_token": token},
                        files=[("files", ("x.pdf", b"hello", "application/pdf"))],
                        headers={"Accept": "application/json"})
    assert r.json()["errors"][0]["error"] == "error.not_pdf"


def test_language_switch(app_client):
    app_client.get("/lang/en")
    assert "Daily summary" in app_client.get("/orders").text
    app_client.get("/lang/fi")
    assert "Päivän yhteenveto" in app_client.get("/orders").text


def test_summary_and_export(app_client):
    setup_workspace(app_client)
    upload(app_client, "fake_de_hsm.pdf")
    assert app_client.get("/summary").status_code == 200
    data = json.loads(app_client.get("/export?fmt=json").content)
    assert isinstance(data, list) and data


def test_users_and_permissions(app_client):
    token = csrf_of(app_client)
    app_client.post("/users", data={"csrf_token": token, "username": "worker", "password": "workerpass123"})
    assert "worker" in app_client.get("/users").text

    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as other:
        r = other.get("/login")
        t = re.search(r'name="csrf_token" value="([^"]+)"', r.text).group(1)
        r = other.post("/login", data={"csrf_token": t, "username": "worker", "password": "wrongpass"})
        assert r.status_code == 401
        other.post("/login", data={"csrf_token": t, "username": "worker", "password": "workerpass123"})
        assert other.get("/orders").status_code == 200
        assert other.get("/settings").status_code == 403


def test_settings_save(app_client):
    token = csrf_of(app_client)
    r = app_client.post("/settings", data={
        "csrf_token": token, "company_id": "1", "type_id": "2", "salesperson_id": "",
        "payer_rules": "HSM = 90001 = HSM GmbH", "own_company_names": "Esimerkki Huolto",
        "retention_days": "0", "title_template": "{store_name} / {short_fault}",
        "description_template": "{order_date} {order_number}", "additional_info_template": "LIN: {lin}",
        "store_code_alt_prefix": "FI", "cutoff_time": "16:00", "llm_provider": "", "llm_model": "",
        "text_method": "text", "prompt_variant": "v2", "csv_delimiter": ";"})
    assert r.status_code == 200
    exported = app_client.get("/settings/export").json()
    assert exported["company_id"] == 1 and exported["cutoff_time"] == "16:00"
    assert exported["payer_rules"][0]["payer_id"] == 90001
    # put the fixture settings back for other tests
    setup_workspace(app_client)


def test_requires_login():
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as anon:
        r = anon.get("/orders", follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == "/login"
        assert anon.get("/api/orders/status", headers={"Accept": "application/json"}).status_code == 401


def test_summary_opens_on_tomorrow_after_cutoff():
    from datetime import datetime

    from app.web.common import TZ
    from app.web.routes_orders import current_summary_day

    evening = datetime(2026, 12, 10, 23, 53, tzinfo=TZ)
    morning = datetime(2026, 12, 10, 9, 0, tzinfo=TZ)
    assert current_summary_day("15:30", evening).isoformat() == "2026-12-11"
    assert current_summary_day("15:30", morning).isoformat() == "2026-12-10"
    assert current_summary_day("15:30", datetime(2026, 12, 10, 15, 30, tzinfo=TZ)).isoformat() == "2026-12-11"


def test_unknown_document_has_no_downloads(app_client):
    order_id = upload(app_client, "not_an_order.pdf")["created"][0]
    page = app_client.get(f"/orders/{order_id}").text
    assert f"/orders/{order_id}/json" not in page
    assert 'action="/orders/%d/save"' % order_id not in page
