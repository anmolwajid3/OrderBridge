"""Rule-based reader for Lidl service order PDFs (German and Finnish).

It does not guess: it only reads text that sits next to a known label or in
a known table column. Every value it returns comes with the PDF line it was
read from ("evidence"), so a reviewer can see where it came from.

Layout (both languages share it):

page 1  header "Bestellung <no> vom <date>" / "Tilaus <no> Alkaen <date>"
        contact block (name, email, phone)
        supplier block ("Lieferant" / "Liikekumppani")
        invoice recipient ("Im Name und auf Rechnung von" / "Laskutettavan ...")
page 2  one table row per item: item no | G/L + internal order | order type |
        inventory type + problem type | model, LIN, serial | service location | date
        remark row ("Bemerkung" / "Kuvaus")
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from ...pipeline.pdf_text import PdfDocument, Word, group_lines, line_text

# ------------------------------------------------------------------ labels

DE_MARKERS = ["Bestellung", "Lieferant", "Bemerkung", "Leistungsstandort", "Problemtyp", "Inventartyp"]
FI_MARKERS = ["Tilaus", "Liikekumppani", "Kuvaus", "Suorituspaikka", "Vikatyyppi", "Kalustotyyppi"]
FORMAT_MARKERS = ["Toimeksianto", "Lidl"]

CONTACT_LABELS = {"Abteilung/", "Abteilung", "Yhteystiedot", "Kontakt"}
EMAIL_LABELS = {"Email", "E-Mail", "E-mail", "Sähköposti"}
PHONE_LABELS = {"Tel.", "Telefon", "Puhelin"}
SUPPLIER_LABELS = {"Lieferant", "Liikekumppani", "Toimittaja"}
RECIPIENT_STARTS = ("Im Name", "Laskutettavan yrityksen")
INVENTORY_LABELS = {"Inventartyp", "Kalustotyyppi"}
PROBLEM_LABELS = {"Problemtyp", "Vikatyyppi"}
MODEL_LABELS = {"Modell:", "Malli:"}
LIN_LABELS = {"LIN:"}
SERIAL_PREFIX = re.compile(r"^(SN:|Sarjanum(?:ero)?:?)", re.IGNORECASE)
REMARK_LABELS = {"Bemerkung", "Bemerkungen", "Kuvaus", "Huomautus"}
LOCATION_HEADERS = {"Leistungsstandort", "Suorituspaikka"}
DATE_HEADERS = {"Leistungs", "Suoritetta"}
INFO_HEADERS = {"Inventar", "Kalustotiedot"}

HEADER_RE = re.compile(
    r"(?:Bestellung|Tilaus)\s+(\d{6,14})\s+(?:vom|Alkaen|alkaen|päivätty)\s+(\d{1,2}\.\d{1,2}\.\d{4})"
)
DATE_RE = re.compile(r"\b(\d{1,2}\.\d{1,2}\.\d{4})\b")
STORE_RE = re.compile(r"^F[Ii]L?0*(\d{1,4})$")
POSTAL_RE = re.compile(r"^(\d{5})\s+(.+)$")


def normalize_store_code(value: str) -> str:
    """FI257, Fi0228, FIL0267 -> FI0257, FI0228, FI0267."""
    if not value:
        return ""
    match = STORE_RE.match(value.strip())
    if not match:
        return value.strip().upper()
    return f"FI{int(match.group(1)):04d}"


@dataclass
class RuleResult:
    fields: dict[str, str] = field(default_factory=dict)
    evidence: dict[str, str] = field(default_factory=dict)
    notes: list[dict] = field(default_factory=list)  # review reasons found while reading

    def put(self, name: str, value: str, source: str = "") -> None:
        value = (value or "").strip()
        if value:
            self.fields[name] = value
            if source:
                self.evidence[name] = source.strip()


# ------------------------------------------------------------------ detection

def detect(doc: PdfDocument) -> tuple[bool, str]:
    """Return (is_known_format, language 'de'|'fi'|'')."""
    text = doc.plain_text
    de = sum(1 for m in DE_MARKERS if m in text)
    fi = sum(1 for m in FI_MARKERS if m in text)
    fmt = all(m in text for m in FORMAT_MARKERS)
    language = "de" if de > fi else "fi" if fi > de else ""
    known = fmt and max(de, fi) >= 3 and HEADER_RE.search(text) is not None
    return known, language


# ------------------------------------------------------------------ helpers

def _first_line_with_label(lines: list[list[Word]], labels: set[str], max_x: float = 120) -> int:
    for i, line in enumerate(lines):
        if line[0].x0 <= max_x and line[0].text in labels:
            return i
    return -1


def _words_right_of(line: list[Word], min_x: float) -> str:
    return " ".join(w.text for w in line if w.x0 >= min_x)


def _words_left_of(line: list[Word], max_x: float) -> str:
    return " ".join(w.text for w in line if w.x0 < max_x)


def _band(words: list[Word], x_min: float, x_max: float) -> list[Word]:
    return [w for w in words if x_min <= w.x0 < x_max]


def _lines_text(words: list[Word]) -> list[str]:
    return [line_text(line) for line in group_lines(words)]


# ------------------------------------------------------------------ page 1

def _read_header(doc: PdfDocument, res: RuleResult) -> None:
    match = HEADER_RE.search(doc.plain_text)
    if match:
        res.put("order_number", match.group(1), match.group(0))
        res.put("order_date", match.group(2), match.group(0))


def _read_page1(doc: PdfDocument, res: RuleResult) -> None:
    if not doc.pages_words:
        return
    lines = group_lines(doc.pages_words[0])

    i = _first_line_with_label(lines, CONTACT_LABELS)
    if i >= 0:
        res.put("contact_name", _words_right_of(lines[i], 180), line_text(lines[i]))

    i = _first_line_with_label(lines, EMAIL_LABELS)
    if i >= 0:
        value = _words_right_of(lines[i], 180)
        if "@" in value:
            res.put("contact_email", value.split()[0], line_text(lines[i]))

    i = _first_line_with_label(lines, PHONE_LABELS)
    if i >= 0:
        res.put("contact_phone", _words_right_of(lines[i], 180), line_text(lines[i]))

    i = _first_line_with_label(lines, SUPPLIER_LABELS)
    if i >= 0 and i + 1 < len(lines):
        name = _words_left_of(lines[i + 1], 220)
        res.put("supplier_name", name, line_text(lines[i]) + " / " + name)
        address = [_words_left_of(lines[j], 220) for j in range(i + 2, min(i + 4, len(lines)))]
        res.put("supplier_address", ", ".join(a.rstrip(",") for a in address if a))

    for j, line in enumerate(lines):
        if line_text(line).startswith(RECIPIENT_STARTS) and j + 1 < len(lines):
            res.put("invoice_recipient", line_text(lines[j + 1]), line_text(lines[j + 1]))
            break


# ------------------------------------------------------------------ page 2

def _find_item_page(doc: PdfDocument) -> int:
    for index, words in enumerate(doc.pages_words):
        texts = {w.text for w in words}
        if texts & (INVENTORY_LABELS | PROBLEM_LABELS) and texts & REMARK_LABELS:
            return index
    return -1


def _read_items(doc: PdfDocument, res: RuleResult) -> None:
    page_index = _find_item_page(doc)
    if page_index < 0:
        return
    words = doc.pages_words[page_index]

    def header_x(names: set[str], default: float) -> float:
        for w in words:
            if w.text in names and w.top < 135:
                return w.x0
        return default

    loc_x = header_x(LOCATION_HEADERS, 436)
    date_x = header_x(DATE_HEADERS, 524)
    info_x = header_x(INFO_HEADERS, 320)
    inv_label = next((w for w in words if w.text in INVENTORY_LABELS), None)
    desc_x = inv_label.x0 if inv_label else 232

    remark_label = next((w for w in words if w.text in REMARK_LABELS and w.x0 < 100), None)
    store_word = next(
        (w for w in words if loc_x - 5 <= w.x0 < date_x - 5 and STORE_RE.match(w.text)), None
    )
    if store_word is None or remark_label is None:
        res.notes.append({"code": "layout_not_recognised", "params": {}})
        return

    top_min = store_word.top - 8
    top_max = remark_label.top - 2
    row = [w for w in words if top_min <= w.top < top_max]

    # Item number (Lidl order line / "fault" number)
    items = [w for w in _band(row, 35, 100) if re.fullmatch(r"\d{9,14}", w.text)]
    if items:
        res.put("item_number", items[0].text, f"Pos 1: {items[0].text}")
    if len(items) > 1:
        res.notes.append({"code": "multiple_positions", "params": {"count": len(items)}})
    # A second position number ("2") in the Pos column is also a sign of several rows
    positions = [w for w in _band(row, 15, 35) if w.text.isdigit()]
    if len(positions) > 1 and len(items) <= 1:
        res.notes.append({"code": "multiple_positions", "params": {"count": len(positions)}})

    # G/L account + internal order number
    for w in _band(row, 100, 170):
        if re.fullmatch(r"\d{6}", w.text):
            res.put("gl_account", w.text, w.text)
        elif re.fullmatch(r"\d{7,10}", w.text):
            res.put("internal_order_number", w.text, w.text)

    # Order type ("Lidl Filiale / Reparatur", "Lidl-myymälän / korjaus")
    type_lines = _lines_text(_band(row, 170, desc_x - 2))
    if type_lines:
        res.put("order_type", type_lines[-1], " / ".join(type_lines))

    # Inventory type and problem type
    desc_words = _band(row, desc_x - 2, info_x - 2)
    inv_top = next((w.top for w in desc_words if w.text in INVENTORY_LABELS), None)
    prob_top = next((w.top for w in desc_words if w.text in PROBLEM_LABELS), None)
    if inv_top is not None:
        end = prob_top if prob_top is not None else 1e9
        between = [w for w in desc_words if inv_top + 2 < w.top < end - 1 and w.text not in INVENTORY_LABELS]
        value = " ".join(_lines_text(between))
        res.put("inventory_type", value, value)
    if prob_top is not None:
        after = [w for w in desc_words if w.top > prob_top + 2]
        value = " ".join(_lines_text(after))
        res.put("problem_type", value, value)

    # Device: model, LIN, serial
    info_words = _band(row, info_x - 2, loc_x - 3)
    lin_label = next((w for w in info_words if w.text in LIN_LABELS), None)
    model_label = next((w for w in info_words if w.text in MODEL_LABELS), None)
    serial_label = next((w for w in info_words if SERIAL_PREFIX.match(w.text)), None)
    value_x = (model_label.x1 + 2) if model_label else info_x + 30
    if lin_label is not None:
        model_words = [
            w for w in info_words
            if w.top < lin_label.top - 2 and w.x0 >= value_x - 5 and w.text not in MODEL_LABELS
        ]
        model = " ".join(_lines_text(model_words))
        res.put("device_model", model, model)
        lin_line = [w for w in info_words if abs(w.top - lin_label.top) < 2.5 and w.x0 > lin_label.x0]
        value = " ".join(w.text for w in lin_line)
        res.put("lin", value, "LIN: " + value)
    if serial_label is not None:
        rest = SERIAL_PREFIX.sub("", serial_label.text).strip()
        others = [w.text for w in info_words if abs(w.top - serial_label.top) < 2.5 and w.x0 > serial_label.x0]
        value = " ".join([rest] + others).strip()
        res.put("serial_number", value, f"{serial_label.text} {' '.join(others)}".strip())

    # Service location (store)
    loc_lines = _lines_text(_band(row, loc_x - 3, date_x - 3))
    if loc_lines:
        res.put("store_code", normalize_store_code(loc_lines[0].split()[0]), loc_lines[0])
        rest = loc_lines[1:]
        street, postal, city, country = "", "", "", ""
        for text in rest:
            m = POSTAL_RE.match(text)
            if m and not postal:
                postal, city = m.group(1), m.group(2)
            elif not street and not postal:
                street = text
            elif postal:
                country = text
        res.put("service_street", street, street)
        res.put("service_postal_code", postal, f"{postal} {city}")
        res.put("service_city", city, f"{postal} {city}")
        res.put("service_country", country, country)

    # Due date / service date
    for w in _band(row, date_x - 3, 10_000):
        m = DATE_RE.search(w.text)
        if m:
            res.put("due_date", m.group(1), w.text)
            break

    # Remark: everything right of the label until the next label in the left column
    next_label = min(
        (w.top for w in words if w.x0 < 100 and w.top > remark_label.top + 6),
        default=remark_label.top + 60,
    )
    remark_words = [w for w in words if w.x0 >= 95 and remark_label.top - 4 <= w.top < next_label - 3]
    remark = " ".join(_lines_text(remark_words))
    res.put("remark", remark, remark_label.text + " " + remark)


# ------------------------------------------------------------------ entry point

def read(doc: PdfDocument) -> RuleResult:
    res = RuleResult()
    known, language = detect(doc)
    res.fields["document_language"] = language
    if not known:
        res.notes.append({"code": "unknown_document", "params": {}})
        return res
    _read_header(doc, res)
    _read_page1(doc, res)
    _read_items(doc, res)
    return res
