"""Business rules and checks for Lidl orders -> Allteq."""

from __future__ import annotations

import re
from datetime import datetime

from ...pipeline.merge import normalize

FORMATS = {
    "order_number": re.compile(r"^\d{10}$"),
    "store_code": re.compile(r"^FI\d{4}$"),
    "item_number": re.compile(r"^\d{12}$"),
    "order_date": re.compile(r"^\d{1,2}\.\d{1,2}\.\d{4}$"),
    "due_date": re.compile(r"^\d{1,2}\.\d{1,2}\.\d{4}$"),
    "lin": re.compile(r"^\d{6,12}$"),
}

REQUIRED = ["order_number", "order_date", "store_code", "supplier_name", "remark"]


def reason(reason_code: str, /, **params) -> dict:
    return {"code": reason_code, "params": params}


def check_formats(fields: dict[str, str]) -> list[dict]:
    reasons = []
    for name in REQUIRED:
        if not fields.get(name):
            reasons.append(reason("missing_field", field=name))
    for name, pattern in FORMATS.items():
        value = fields.get(name)
        if value and not pattern.match(value):
            reasons.append(reason("bad_format", field=name, value=value))
        elif value and name.endswith("date"):
            try:
                datetime.strptime(value, "%d.%m.%Y")
            except ValueError:
                reasons.append(reason("bad_format", field=name, value=value))
    return reasons


def decide_payer(supplier: str, settings: dict) -> tuple[int | None, dict | None, str]:
    """Return (payer_id, review_reason, manufacturer_hint).

    payer_id None = leave empty so Allteq uses the store's default payer.
    """
    norm = normalize(supplier)
    if not norm:
        return None, None, ""
    for rule in settings.get("payer_rules") or []:
        match = normalize(rule.get("match", ""))
        if match and match in norm:
            try:
                payer = int(rule.get("payer_id"))
            except (TypeError, ValueError):
                return None, reason("payer_rule_invalid", rule=rule.get("match", "")), supplier
            return payer, None, supplier
    for own in settings.get("own_company_names") or []:
        if normalize(own) and normalize(own) in norm:
            return None, None, ""
    if not (settings.get("payer_rules") or settings.get("own_company_names")):
        # Rules not configured yet: cannot say who pays.
        return None, reason("payer_rules_missing"), ""
    return None, reason("unknown_supplier", supplier=supplier), ""


def check_customer(fields: dict[str, str], customer: dict | None, customers_loaded: bool) -> list[dict]:
    code = fields.get("store_code", "")
    if not code:
        return []
    if not customers_loaded:
        return [reason("no_customer_list")]
    if customer is None:
        return [reason("store_not_found", code=code)]
    pdf_postal = fields.get("service_postal_code", "")
    if pdf_postal and customer.get("postal_code") and pdf_postal != str(customer["postal_code"]).zfill(5):
        return [
            reason(
                "address_mismatch",
                code=code,
                pdf=f"{fields.get('service_street', '')} {pdf_postal}".strip(),
                list=f"{customer.get('address', '')} {customer.get('postal_code', '')}".strip(),
            )
        ]
    return []
