"""Import the ERP customer list (Excel or CSV) and look customers up by store code."""

from __future__ import annotations

import csv
import io
import re
from typing import Any

from sqlalchemy.orm import Session

from .db import Customer
from .profiles.lidl_allteq.rules import normalize_store_code

# Accept both the Finnish Allteq export headers and English ones.
COLUMN_ALIASES = {
    "erp_id": ["tunnus", "id", "customer id", "asiakasnumero"],
    "name": ["nimi", "name"],
    "address": ["osoite", "address"],
    "postal_code": ["postinumero", "postal code"],
    "city": ["postitoimipaikka", "city"],
    "payer_id": ["maksaja - tunnus", "payer - id", "payer id"],
    "payer_name": ["maksaja - nimi", "payer - name", "payer name"],
    "code": ["myymälä", "store code", "store", "koodi"],
}
CODE_IN_NAME = re.compile(r"\b(F[Ii]L?\d{3,4})\b")


class CustomerImportError(Exception):
    pass


def _rows_from_xlsx(data: bytes) -> list[list[Any]]:
    from openpyxl import load_workbook

    wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    ws = wb.worksheets[0]
    return [list(r) for r in ws.iter_rows(values_only=True)]


def _rows_from_csv(data: bytes) -> list[list[Any]]:
    text = data.decode("utf-8-sig", errors="replace")
    dialect = csv.Sniffer().sniff(text[:4096], delimiters=";,\t") if text.strip() else csv.excel
    return [row for row in csv.reader(io.StringIO(text), dialect)]


def parse_customer_file(filename: str, data: bytes) -> list[dict[str, Any]]:
    name = filename.lower()
    if name.endswith((".xlsx", ".xlsm")):
        rows = _rows_from_xlsx(data)
    elif name.endswith((".csv", ".txt")):
        rows = _rows_from_csv(data)
    else:
        raise CustomerImportError("error.customer_file_type")
    if not rows:
        raise CustomerImportError("error.customer_file_empty")

    header = [str(c or "").strip().lower() for c in rows[0]]
    index: dict[str, int] = {}
    for key, aliases in COLUMN_ALIASES.items():
        for alias in aliases:
            if alias in header:
                index[key] = header.index(alias)
                break
    if "erp_id" not in index or "name" not in index:
        raise CustomerImportError("error.customer_file_columns")

    def cell(row: list[Any], key: str) -> str:
        i = index.get(key)
        if i is None or i >= len(row) or row[i] is None:
            return ""
        value = row[i]
        if isinstance(value, float) and value.is_integer():
            value = int(value)
        return str(value).strip()

    customers = []
    for row in rows[1:]:
        erp_id = cell(row, "erp_id")
        if not erp_id.isdigit():
            continue  # e.g. the English translation row in the export
        name_value = cell(row, "name")
        code = cell(row, "code")
        if not code:
            match = CODE_IN_NAME.search(name_value)
            code = match.group(1) if match else ""
        if not code:
            continue
        postal = cell(row, "postal_code")
        payer = cell(row, "payer_id")
        customers.append(
            {
                "code": normalize_store_code(code),
                "erp_id": int(erp_id),
                "name": name_value,
                "address": cell(row, "address"),
                "postal_code": postal.zfill(5) if postal.isdigit() else postal,
                "city": cell(row, "city"),
                "payer_id": int(payer) if payer.isdigit() else None,
                "payer_name": cell(row, "payer_name"),
            }
        )
    if not customers:
        raise CustomerImportError("error.customer_file_no_rows")
    return customers


def replace_customers(db: Session, workspace_id: int, customers: list[dict[str, Any]]) -> int:
    db.query(Customer).filter(Customer.workspace_id == workspace_id).delete()
    for c in customers:
        db.add(Customer(workspace_id=workspace_id, **c))
    db.commit()
    return len(customers)


def customer_to_dict(c: Customer) -> dict[str, Any]:
    return {
        "code": c.code,
        "erp_id": c.erp_id,
        "name": c.name,
        "address": c.address,
        "postal_code": c.postal_code,
        "city": c.city,
        "payer_id": c.payer_id,
        "payer_name": c.payer_name,
    }


def make_lookup(db: Session, workspace_id: int):
    rows = db.query(Customer).filter(Customer.workspace_id == workspace_id).all()
    by_code = {c.code: customer_to_dict(c) for c in rows}

    def find(code: str) -> dict | None:
        return by_code.get(normalize_store_code(code))

    return find, bool(by_code)
