# Field mapping: Lidl order PDF → Allteq work order

The values in the examples below are made up.

| Allteq field (Finnish label) | API field (`POST /api/activity`) | Where the value comes from | How it is filled |
|---|---|---|---|
| Yritys | `CompanyId` | fixed | Settings (empty = left out) |
| Tyyppi | `TypeId` | fixed | Settings |
| Myyjä | `SalesPersonId` | fixed | Settings |
| Tilaaja | `CustomerSubscriberId` | store code in the service location column (`FI9001`) | looked up in the customer list |
| Maksaja | `CustomerPayerId` | supplier ("Lieferant" / "Liikekumppani") | payer rule (e.g. HSM → HSM's ID); otherwise empty = store's default payer |
| Otsikko | `Title` | store name + short fault | template `{store_name} / {short_fault}` |
| Kuvaus | `Description` | order date, store code, order number, contact, remark | template |
| Viitteenne | `YourReference` | order number | always the order number |
| Lisätieto | `AdditionalInformation` | device model, LIN, serial, inventory/problem type, manufacturer, order line, deadline | template, empty lines dropped |
| Asiakkuuden yhteyshenkilö | `ContactPersons[0]` | contact block (name, email, phone) | can be switched off |
| Tila, Toimenpide, Vastuuhenkilö, Aikaväli, Maksuehto… | – | not in the order | left empty; set by the user in Allteq |

The original PDF is not part of the JSON. Users attach it in Allteq so the
installer can still use the QR code.

## PDF labels (German / Finnish)

| Meaning | German | Finnish |
|---|---|---|
| Order number + date | Bestellung … vom … | Tilaus … Alkaen … |
| Contact | Abteilung / Email / Tel. | Yhteystiedot / Sähköposti / Puhelin |
| Supplier | Lieferant | Liikekumppani |
| Invoiced unit (not the store) | Im Name und auf Rechnung von | Laskutettavan yrityksen nimi ja osoite |
| Order line number | Auftrag Nr | Tilausnumero |
| Order type | Reparatur | korjaus |
| Inventory type | Inventartyp | Kalustotyyppi |
| Problem type | Problemtyp | Vikatyyppi |
| Model / LIN / serial | Modell / LIN / SN | Malli / LIN / Sarjanumero |
| Service location (store) | Leistungsstandort | Suorituspaikka |
| Service date / deadline | Leistungs Datum/Zeitraum | Suoritettava viimeistään |
| Remark (fault text) | Bemerkung | Kuvaus |

## Template placeholders

Any extracted field can be used in templates, plus:
`{store_name}` (from the customer list), `{store_code_alt}` (store code with a
custom prefix, e.g. `FIL9001`) and `{short_fault}` (AI-written title phrase;
without AI, the first sentence of the remark).
