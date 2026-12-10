"""Generate synthetic (made-up) Lidl-style order PDFs for tests and demos.

The real example orders are confidential, so the public repository only
contains these fakes. They copy the layout (label positions) of the real
documents but every store, person, number and text is invented.

    python scripts/make_fake_orders.py            # writes tests/fixtures/
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "tests" / "fixtures"
W, H = A4
FONT = "Helvetica"
SIZE = 8


def put(c: canvas.Canvas, x: float, top: float, text: str, size: float = SIZE) -> None:
    """Draw text so that pdfplumber reports roughly the given 'top' (distance from page top)."""
    c.setFont(FONT, size)
    c.drawString(x, H - top - size * 0.78, text)


DE = {
    "header": ("Bestellung", "vom"),
    "qr": "QR-Code durch Lidl zu scannen",
    "contact": ("Abteilung/", "Email", "Tel."),
    "supplier": "Lieferant",
    "fm": "FM-Ansprechpartner",
    "info": "Angabe zu Leistung Erbringung und Rechnungserstellung",
    "recipient": "Im Name und auf Rechnung von (auf der Rechnung als Leistungsempfänger mit Anschrift unbedingt angeben)",
    "dispatch": "Rechnungsversand",
    "country": "Finnland",
    "valid": "Diese Bestellung wurde elektronisch erstellt und ist ohne Unterschrift gültig",
    "inv": "Inventartyp", "prob": "Problemtyp", "model": "Modell:", "serial": "SN:",
    "store_type": "Lidl Filiale", "order_type": "Reparatur", "remark": "Bemerkung", "photos": "Fotos",
    "page": "Seite {n} von 2",
}
FI = {
    "header": ("Tilaus", "Alkaen"),
    "qr": "Skannaa QR-koodi myFM-sovelluksella",
    "contact": ("Yhteystiedot", "Sähköposti", "Puhelin"),
    "supplier": "Liikekumppani",
    "fm": "FM yhteyshenkilö",
    "info": "Palvelun suoritusta ja laskutusta koskevat tiedot",
    "recipient": "Laskutettavan yrityksen nimi ja osoite (varmista, että nämä tiedot näkyvät laskulla)",
    "dispatch": "Laskun lähetys",
    "country": "Suomi",
    "valid": "Tämä tilaus on luotu sähköisesti ja se on voimassa ilman allekirjoitusta.",
    "inv": "Kalustotyyppi", "prob": "Vikatyyppi", "model": "Malli:", "serial": "Sarjanum",
    "store_type": "Lidl-myymälän", "order_type": "korjaus", "remark": "Kuvaus", "photos": "Valokuvat",
    "page": "Seite {n} von 2",
}


def draw_order(path: Path, o: dict) -> None:
    L = DE if o["lang"] == "de" else FI
    c = canvas.Canvas(str(path), pagesize=A4)
    c.setTitle("Fake order (synthetic test data)")

    def header() -> None:
        put(c, 21, 25, "Toimeksianto", 10)
        put(c, 21, 68, L["header"][0], 10)
        put(c, 107 if o["lang"] == "de" else 72, 68, o["order_number"], 10)
        put(c, 200 if o["lang"] == "de" else 165, 68, L["header"][1], 10)
        put(c, 238 if o["lang"] == "de" else 222, 68, o["order_date"], 10)
        put(c, 461, 77, L["qr"], 7)

    def footer(n: int) -> None:
        put(c, 504, 746, L["page"].format(n=n), 7)
        put(c, 20, 767, "Lidl Suomi Kommandiittiyhtiö", 7)
        put(c, 20, 776, "Niittymäentie 7", 7)

    # ---- page 1
    header()
    put(c, 30, 134, L["contact"][0]); put(c, 228, 135, o["contact_name"])
    put(c, 30, 153, L["contact"][1]); put(c, 228, 153, o["contact_email"])
    put(c, 30, 171, L["contact"][2]); put(c, 228, 171, o["contact_phone"])
    put(c, 30, 219, L["supplier"])
    put(c, 30, 237, o["supplier_name"]); put(c, 228, 237, L["fm"])
    put(c, 30, 255, o["supplier_street"]); put(c, 228, 255, L["contact"][1]); put(c, 336, 255, "huolto@example.com")
    put(c, 30, 273, o["supplier_city"])
    put(c, 21, 302, L["info"])
    put(c, 21, 316, L["recipient"])
    put(c, 21, 330, o["recipient"])
    put(c, 21, 351, L["dispatch"])
    put(c, 21, 366, f"Lidl Suomi Ky, Niittymäentie 7, 02200 Espoo, {L['country']}")
    put(c, 18, 412, L["valid"])
    footer(1)
    c.showPage()

    # ---- page 2
    header()
    if o["lang"] == "de":
        put(c, 105, 93, "Sachkonto", 7); put(c, 524, 98, "Leistungs", 7); put(c, 105, 103, "Kostenkat.", 7)
        put(c, 21, 109, "Pos", 7); put(c, 44, 109, "Auftrag Nr", 7); put(c, 173, 109, "Best. Typ", 7)
        put(c, 232, 109, "Best. Bezeichnung", 7); put(c, 320, 109, "Inventar Information", 7)
        put(c, 436, 109, "Leistungsstandort", 7); put(c, 524, 109, "Datum/", 7)
        put(c, 105, 114, "Innenauftrags", 7); put(c, 524, 119, "Zeitraum", 7); put(c, 105, 124, "nummer", 7)
    else:
        put(c, 105, 93, "Sachkonto", 7); put(c, 524, 93, "Suoritetta", 7)
        put(c, 21, 103, "Pos", 7); put(c, 44, 103, "Tilausnumer", 7); put(c, 105, 103, "Kostenkat.", 7)
        put(c, 524, 103, "va", 7); put(c, 173, 109, "Tyyppi", 7); put(c, 232, 109, "Lyhyt kuvaus", 7)
        put(c, 320, 109, "Kalustotiedot", 7); put(c, 436, 109, "Suorituspaikka", 7)
        put(c, 21, 114, "itio", 7); put(c, 44, 114, "o", 7); put(c, 105, 114, "Innenauftrags", 7)
        put(c, 524, 114, "viimeistää", 7); put(c, 105, 124, "nummer", 7); put(c, 524, 124, "n", 7)

    put(c, 232, 138, L["inv"])
    put(c, 104, 139, o["gl_account"]); put(c, 436, 139, o["store_code"])
    put(c, 524, 140, o["due_date"])
    put(c, 357, 144, o["model_1"])
    put(c, 320, 149, L["model"])
    put(c, 104, 153, o["internal_order"]); put(c, 232, 153, o["inventory_type"])
    if o.get("model_2"):
        put(c, 357, 153, o["model_2"])
    put(c, 172, 159, L["store_type"]); put(c, 436, 159, o["street"])
    put(c, 21, 164, "1"); put(c, 44, 164, o["item_number"])
    put(c, 172, 168, L["order_type"])
    put(c, 232, 170, L["prob"])
    put(c, 320, 173, "LIN:"); put(c, 357, 173, o["lin"])
    put(c, 436, 180, o["postal_city"])
    put(c, 232, 185, o["problem_type"])
    if o["lang"] == "de":
        put(c, 320, 188, "SN:"); put(c, 357, 188, o["serial"])
    else:
        put(c, 320, 188, "Sarjanum" + o["serial"])  # real Finnish PDFs glue label and value
    put(c, 436, 191, L["country"])
    put(c, 19, 205, L["remark"]); put(c, 104, 207, o["remark"])
    put(c, 19, 227, L["photos"])
    footer(2)
    c.showPage()
    c.save()


def draw_not_an_order(path: Path) -> None:
    c = canvas.Canvas(str(path), pagesize=A4)
    put(c, 40, 60, "Kokouksen muistio", 14)
    put(c, 40, 100, "Tämä ei ole huoltotilaus. Testitiedosto tuntemattomalle dokumentille.")
    c.showPage()
    c.save()


ORDERS = [
    {
        "file": "fake_de_hsm.pdf", "lang": "de", "order_number": "2009990101", "order_date": "03.03.2026",
        "contact_name": "Testi Henkilö", "contact_email": "testi.henkilo@example.com", "contact_phone": "358900000001",
        "supplier_name": "HSM GmbH + Co. KG", "supplier_street": "Musterstraße 1,", "supplier_city": "12345 Musterstadt, Deutschland",
        "recipient": "Testilä, Varastotie 1, 00100 Testilä, Finnland",
        "gl_account": "425750", "internal_order": "42575011", "store_code": "FI9001", "due_date": "05.03.2026",
        "model_1": "HL 7009", "model_2": "vaakapaalain, oikea", "inventory_type": "L04-01", "street": "Esimerkkikatu 1",
        "item_number": "150000090101", "lin": "1009990101", "postal_city": "00100 Helsinki", "problem_type": "Totalausfall",
        "serial": "990101", "remark": "Paalain ei käynnisty. Näytöllä virhe 12. Korjaus pian.",
        "expected": {"customer_subscriber_id": 91001, "customer_payer_id": 90001, "status": "ready"},
    },
    {
        "file": "fake_fi_service.pdf", "lang": "fi", "order_number": "2009990102", "order_date": "04.03.2026",
        "contact_name": "Maija Esimerkki", "contact_email": "maija.esimerkki@example.com", "contact_phone": "358900000002",
        "supplier_name": "Esimerkki Huolto Oy", "supplier_street": "Huoltotie", "supplier_city": "00200 Helsinki, Suomi",
        "recipient": "Testilä, Varastotie 1, 00100 Testilä, Suomi",
        "gl_account": "425750", "internal_order": "42575016", "store_code": "FI9002", "due_date": "10.03.2026",
        "model_1": "Kassapöytä 2100,", "model_2": "vasen, sininen", "inventory_type": "L06-02", "street": "Testikatu 2",
        "item_number": "150000090102", "lin": "1009990102", "postal_city": "00200 Helsinki", "problem_type": "Mekaaninen vaurio",
        "serial": "171-000000-10-002", "remark": "kassahihnan jakajan stoppari irti. teippi ei pidä.",
        "expected": {"customer_subscriber_id": 91002, "customer_payer_id": None, "status": "ready"},
    },
    {
        "file": "fake_fi_unknown_supplier.pdf", "lang": "fi", "order_number": "2009990103", "order_date": "05.03.2026",
        "contact_name": "Pekka Testaaja", "contact_email": "pekka.testaaja@example.com", "contact_phone": "358900000003",
        "supplier_name": "Tuntematon Yritys Oy", "supplier_street": "Jokutie", "supplier_city": "00300 Helsinki, Suomi",
        "recipient": "Testilä, Varastotie 1, 00100 Testilä, Suomi",
        "gl_account": "425750", "internal_order": "42575005", "store_code": "FI9003", "due_date": "12.03.2026",
        "model_1": "Sisääntuloportti", "model_2": "Easygate", "inventory_type": "L07-06", "street": "Porttikuja 3",
        "item_number": "150000090103", "lin": "1009990103", "postal_city": "00300 Helsinki", "problem_type": "Avaus/sulkeminen ei toimi",
        "serial": "", "remark": "portti ei sulkeudu.",
        "expected": {"customer_subscriber_id": 91003, "customer_payer_id": None, "status": "review", "reason": "unknown_supplier"},
    },
    {
        "file": "fake_fi_store_missing.pdf", "lang": "fi", "order_number": "2009990104", "order_date": "06.03.2026",
        "contact_name": "Liisa Kokeilu", "contact_email": "liisa.kokeilu@example.com", "contact_phone": "358900000004",
        "supplier_name": "Esimerkki Huolto Oy", "supplier_street": "Huoltotie", "supplier_city": "00200 Helsinki, Suomi",
        "recipient": "Testilä, Varastotie 1, 00100 Testilä, Suomi",
        "gl_account": "425750", "internal_order": "42575016", "store_code": "FI9999", "due_date": "13.03.2026",
        "model_1": "Pakastearkku", "model_2": "", "inventory_type": "L05-02", "street": "Kaukainen tie 9",
        "item_number": "150000090104", "lin": "1009990104", "postal_city": "99999 Kaukana", "problem_type": "Ei jäähdy",
        "serial": "PA-1", "remark": "arkku ei kylmene.",
        "expected": {"customer_subscriber_id": None, "customer_payer_id": None, "status": "review", "reason": "store_not_found"},
    },
]

CUSTOMER_HEADERS_FI = ["Org.", "Toim.", "Tunnus", "Nimi", "Lisänimi", "Y-Tunnus", "Osoite", "Postinumero",
                       "Postitoimipaikka", "Maksaja - Tunnus", "Maksaja - Nimi"]
CUSTOMER_HEADERS_EN = ["Org. (organisation)", "Supplier", "ID", "Name", "Additional name", "Business ID", "Address",
                       "Postal code", "City", "Payer - ID", "Payer - Name"]
CUSTOMERS = [
    [None, None, 91001, "FI9001 Lidl Helsinki Esimerkki", None, None, "Esimerkkikatu 1", "00100", "Helsinki", 90000, "Lidl Suomi Ky"],
    [None, None, 91002, "FI9002 Lidl Helsinki Testi", None, None, "Testikatu 2", "00200", "Helsinki", 90000, "Lidl Suomi Ky"],
    [None, None, 91003, "FI9003 Lidl Helsinki Portti", None, None, "Porttikuja 3", "00300", "Helsinki", 90000, "Lidl Suomi Ky"],
]
SETTINGS = {
    "own_company_names": ["Esimerkki Huolto"],
    "payer_rules": [{"match": "HSM", "payer_id": 90001, "payer_name": "HSM GmbH + Co. KG"}],
    "store_code_alt_prefix": "FIL",
}


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "orders").mkdir(exist_ok=True)
    (OUT / "ground_truth").mkdir(exist_ok=True)
    for o in ORDERS:
        draw_order(OUT / "orders" / o["file"], o)
        exp = o["expected"]
        truth = {
            "pdf": o["file"],
            "expected": {
                "order_number": o["order_number"], "your_reference": o["order_number"], "order_date": o["order_date"],
                "store_code": o["store_code"], "supplier_name": o["supplier_name"], "contact_name": o["contact_name"],
                "lin": o["lin"], "serial_number": o["serial"], "item_number": o["item_number"], "remark": o["remark"],
                "customer_subscriber_id": exp["customer_subscriber_id"], "customer_payer_id": exp["customer_payer_id"],
            },
            "expected_status": exp["status"],
            "expected_reason": exp.get("reason"),
            "notes": "Synthetic test data.",
        }
        (OUT / "ground_truth" / (Path(o["file"]).stem + ".json")).write_text(
            json.dumps(truth, ensure_ascii=False, indent=2), encoding="utf-8")
    draw_not_an_order(OUT / "orders" / "not_an_order.pdf")

    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.append(CUSTOMER_HEADERS_FI)
    ws.append(CUSTOMER_HEADERS_EN)
    for row in CUSTOMERS:
        ws.append(row)
    wb.save(OUT / "customers_fake.xlsx")
    (OUT / "settings_fake.json").write_text(json.dumps(SETTINGS, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Wrote fake orders to {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
