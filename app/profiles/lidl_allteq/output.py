"""Turn extracted fields into the Allteq work order (POST /api/activity body) and CSV."""

from __future__ import annotations

import csv
import io
import re
import string
from typing import Any

# ActivityCreateModel fields the pilot fills. Order = order on the review screen.
ERP_FIELDS = [
    "CompanyId",
    "TypeId",
    "SalesPersonId",
    "CustomerSubscriberId",
    "CustomerPayerId",
    "Title",
    "Description",
    "YourReference",
    "AdditionalInformation",
    "ContactPersons",
]
INT_FIELDS = {"CompanyId", "TypeId", "SalesPersonId", "CustomerSubscriberId", "CustomerPayerId"}
TITLE_MAX = 200
DESCRIPTION_MAX = 10000
ADDITIONAL_MAX = 5000


class _Blank(dict):
    def __missing__(self, key):  # unknown placeholders become empty text
        return ""


def _placeholders(template: str) -> list[str]:
    return [name for _, name, _, _ in string.Formatter().parse(template) if name]


def render(template: str, values: dict[str, Any]) -> str:
    try:
        text = template.format_map(_Blank({k: ("" if v is None else v) for k, v in values.items()}))
    except (ValueError, IndexError):
        text = template
    text = re.sub(r"[ \t]{2,}", " ", text)
    text = re.sub(r"\s+-\s*$", "", text.strip())  # dangling " -" when the last part is empty
    text = re.sub(r"^\s*-\s+", "", text)
    text = re.sub(r"\s+/\s*$", "", text)
    return text.strip()


def render_lines(template: str, values: dict[str, Any]) -> str:
    """Render line by line and drop lines whose placeholders are all empty."""
    out = []
    for line in template.splitlines():
        names = _placeholders(line)
        if names and not any(str(values.get(n) or "").strip() for n in names):
            continue
        rendered = render(line, values)
        if rendered:
            out.append(rendered)
    return "\n".join(out)


def to_int(value: Any) -> int | None:
    if value is None or value == "":
        return None
    try:
        return int(str(value).strip())
    except ValueError:
        return None


def fallback_short_fault(fields: dict[str, str]) -> str:
    remark = (fields.get("remark") or "").strip()
    if not remark:
        return fields.get("problem_type", "")
    first = re.split(r"(?<=[.!?])\s", remark, maxsplit=1)[0].rstrip(".!? ")
    if len(first) > 60:
        first = first[:60].rsplit(" ", 1)[0]
    return first


def template_values(fields: dict[str, str], customer: dict | None, settings: dict) -> dict[str, str]:
    store_code = fields.get("store_code", "")
    prefix = settings.get("store_code_alt_prefix") or "FI"
    values = dict(fields)
    values.update(
        {
            "store_name": (customer or {}).get("name") or (f"{store_code} Lidl" if store_code else ""),
            "store_code_alt": (prefix + store_code[2:]) if store_code.startswith("FI") else store_code,
            "short_fault": fields.get("short_fault") or fallback_short_fault(fields),
        }
    )
    return values


def build_erp_body(
    fields: dict[str, str],
    customer: dict | None,
    payer_id: int | None,
    settings: dict,
) -> dict[str, Any]:
    values = template_values(fields, customer, settings)
    body: dict[str, Any] = {
        "CompanyId": to_int(settings.get("company_id")),
        "TypeId": to_int(settings.get("type_id")),
        "SalesPersonId": to_int(settings.get("salesperson_id")),
        "CustomerSubscriberId": (customer or {}).get("erp_id"),
        "CustomerPayerId": payer_id,
        "Title": render(settings.get("title_template", ""), values)[:TITLE_MAX],
        "Description": render(settings.get("description_template", ""), values)[:DESCRIPTION_MAX],
        "YourReference": fields.get("order_number", ""),
        "AdditionalInformation": render_lines(settings.get("additional_info_template", ""), values)[:ADDITIONAL_MAX],
    }
    if settings.get("include_contact_person", True) and fields.get("contact_name"):
        body["ContactPersons"] = [
            {
                "Name": fields.get("contact_name", ""),
                "PhoneNumber": fields.get("contact_phone", ""),
                "Email": fields.get("contact_email", ""),
            }
        ]
    return body


def clean_body(body: dict[str, Any]) -> dict[str, Any]:
    """The file the user downloads: empty values are left out so Allteq uses its defaults."""
    out = {}
    for key in ERP_FIELDS:
        value = body.get(key)
        if value in (None, "", []):
            continue
        out[key] = value
    return out


CSV_COLUMNS = [
    "order_number",
    "order_date",
    "status",
    "review_reasons",
    "store_code",
    "store_name",
    "CustomerSubscriberId",
    "CustomerPayerId",
    "supplier_name",
    "manufacturer",
    "contact_name",
    "contact_phone",
    "contact_email",
    "Title",
    "Description",
    "YourReference",
    "AdditionalInformation",
    "device_model",
    "lin",
    "serial_number",
    "item_number",
    "problem_type",
    "due_date",
    "CompanyId",
    "TypeId",
    "SalesPersonId",
]


def csv_row(order: dict[str, Any]) -> dict[str, Any]:
    fields = order.get("fields") or {}
    body = order.get("output") or {}
    row: dict[str, Any] = {}
    for col in CSV_COLUMNS:
        if col in ("status", "review_reasons", "store_name"):
            row[col] = order.get(col, "")
        elif col in body:
            row[col] = body.get(col)
        else:
            row[col] = fields.get(col, "")
    return {k: ("" if v is None else v) for k, v in row.items()}


def to_csv(rows: list[dict[str, Any]], delimiter: str = ";") -> bytes:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=CSV_COLUMNS, delimiter=delimiter or ";", extrasaction="ignore")
    writer.writeheader()
    for row in rows:
        writer.writerow(row)
    # UTF-8 with BOM so Excel shows ä and ö correctly
    return ("﻿" + buf.getvalue()).encode("utf-8")
