"""Instructions (prompts) for the AI reader.

Three variants exist so the evaluation tool can compare them:
v1 = short, v2 = detailed with label glossary, v3 = v2 + one worked example.
The worked example uses made-up data only (this file is public).
"""

from __future__ import annotations

import json

LLM_FIELDS: dict[str, str] = {
    "order_number": "Lidl order number from the header ('Bestellung <no>' / 'Tilaus <no>'), digits only",
    "order_date": "order date from the header, DD.MM.YYYY",
    "supplier_name": "company under 'Lieferant' / 'Liikekumppani'",
    "contact_name": "Lidl contact person name (top right block)",
    "contact_email": "contact person email",
    "contact_phone": "contact person phone",
    "item_number": "order line number in the item table (12 digits, starts with 15)",
    "store_code": "store code in the service location column, like FI0123",
    "service_street": "street address of the service location",
    "service_postal_code": "postal code of the service location",
    "service_city": "city of the service location",
    "due_date": "date in the last item column (service date / deadline), DD.MM.YYYY",
    "inventory_type": "inventory type code, like L04-01",
    "problem_type": "problem type text exactly as written ('Problemtyp' / 'Vikatyyppi')",
    "device_model": "device model / description exactly as written ('Modell' / 'Malli')",
    "lin": "inventory number after 'LIN:'",
    "serial_number": "serial number after 'SN:' / 'Sarjanumero' (empty if none)",
    "remark": "full remark text ('Bemerkung' / 'Kuvaus') exactly as written",
    "manufacturer": "device manufacturer if it can be told from the supplier or model, else empty",
    "short_fault": "a short Finnish work-order title (2-6 words) naming the device and the fault",
    "document_language": "'de' if the headings are German, 'fi' if Finnish",
}

_KEYS = list(LLM_FIELDS.keys())

_SCHEMA_TEXT = "{\n" + ",\n".join(f'  "{k}": "..."' for k in _KEYS) + ',\n  "uncertain_fields": []\n}'

GLOSSARY = """Label glossary (German -> Finnish -> meaning):
- Bestellung ... vom -> Tilaus ... Alkaen -> order number and order date
- Abteilung / Email / Tel. -> Yhteystiedot / Sähköposti / Puhelin -> Lidl contact person
- Lieferant -> Liikekumppani -> supplier (the company asked to do the job)
- Im Name und auf Rechnung von -> Laskutettavan yrityksen nimi ja osoite -> Lidl unit to invoice (NOT the store)
- Auftrag Nr -> Tilausnumero (item table) -> order line number
- Best. Typ -> Tyyppi -> order type (Reparatur = korjaus = repair)
- Inventartyp -> Kalustotyyppi -> inventory type code
- Problemtyp -> Vikatyyppi -> problem type (Totalausfall = total failure)
- Modell / LIN / SN -> Malli / LIN / Sarjanumero -> device model, inventory no, serial no
- Leistungsstandort -> Suorituspaikka -> service location = the store (code like FI0267 + address)
- Leistungs Datum/Zeitraum -> Suoritettava viimeistään -> service date / deadline
- Bemerkung -> Kuvaus -> remark, the fault description written by the store"""

RULES = """Rules:
- Copy values exactly as they appear in the document. Do not translate, correct or invent.
- If a value is not in the document, use an empty string "".
- Numbers: copy all digits, no spaces.
- Dates: DD.MM.YYYY.
- short_fault is the only field you write yourself: Finnish, 2-6 words, lower case,
  device + fault, the way a service desk would title the job
  (examples of style: "paalain ei toimi", "kassan jakajan stoppari rikki").
- Put the names of fields you are not sure about into "uncertain_fields".
- Answer with one JSON object only, no other text."""

EXAMPLE_INPUT = """Toimeksianto
Tilaus 2009990001 Alkaen 02.03.2026
Yhteystiedot Testi Henkilö
Sähköposti testi.henkilo@example.com
Puhelin 358900000001
Liikekumppani
Esimerkki Huolto Oy
Laskutettavan yrityksen nimi ja osoite (varmista, että nämä tiedot näkyvät laskulla)
Testilä, Testitie 1, 00100 Helsinki, Suomi
Pos Tilausnumero Tyyppi Lyhyt kuvaus Kalustotiedot Suorituspaikka
425750 Kalustotyyppi FI9001 05.03.2026
Malli: Pakastearkku 300, valkoinen
42575016 L05-02
Lidl-myymälän Esimerkkikatu 5
1 150000009999 korjaus Vikatyyppi LIN: 1009999999
00100 Helsinki
Ei jäähdy Sarjanum12345-AB Suomi
Kuvaus Pakastearkku ei kylmene, lämpötila +5. Tuotteet siirretty."""

EXAMPLE_OUTPUT = {
    "order_number": "2009990001",
    "order_date": "02.03.2026",
    "supplier_name": "Esimerkki Huolto Oy",
    "contact_name": "Testi Henkilö",
    "contact_email": "testi.henkilo@example.com",
    "contact_phone": "358900000001",
    "item_number": "150000009999",
    "store_code": "FI9001",
    "service_street": "Esimerkkikatu 5",
    "service_postal_code": "00100",
    "service_city": "Helsinki",
    "due_date": "05.03.2026",
    "inventory_type": "L05-02",
    "problem_type": "Ei jäähdy",
    "device_model": "Pakastearkku 300, valkoinen",
    "lin": "1009999999",
    "serial_number": "12345-AB",
    "remark": "Pakastearkku ei kylmene, lämpötila +5. Tuotteet siirretty.",
    "manufacturer": "",
    "short_fault": "pakastearkku ei kylmene",
    "document_language": "fi",
    "uncertain_fields": [],
}


def system_prompt(variant: str) -> str:
    intro = (
        "You read service order PDFs sent by the retail chain Lidl Finland to maintenance "
        "companies. The documents use either German or Finnish headings. Extract the fields "
        "and return them as JSON."
    )
    if variant == "v1":
        return f"{intro}\n\nReturn this JSON:\n{_SCHEMA_TEXT}\n\n{RULES}"
    fields = "\n".join(f"- {k}: {v}" for k, v in LLM_FIELDS.items())
    text = f"{intro}\n\n{GLOSSARY}\n\nFields:\n{fields}\n\nReturn this JSON:\n{_SCHEMA_TEXT}\n\n{RULES}"
    if variant == "v3":
        text += (
            "\n\nWorked example (made-up data).\nDocument text:\n"
            + EXAMPLE_INPUT
            + "\nCorrect answer:\n"
            + json.dumps(EXAMPLE_OUTPUT, ensure_ascii=False, indent=1)
        )
    return text


def user_text_prompt(document_text: str) -> str:
    return "Document text:\n\"\"\"\n" + document_text.strip() + "\n\"\"\"\nReturn the JSON object."


VISION_USER_PROMPT = "The images are the pages of one order document. Return the JSON object."

PROMPT_VARIANTS = ["v1", "v2", "v3"]
