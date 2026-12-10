"""Runtime settings stored in the database (edited on the Settings page)."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from .db import Setting

DEFAULT_ADDITIONAL_INFO = (
    "Laite: {device_model}\n"
    "LIN: {lin}\n"
    "Sarjanumero: {serial_number}\n"
    "Kalustotyyppi: {inventory_type}\n"
    "Vikatyyppi: {problem_type}\n"
    "Valmistaja / toimittaja: {manufacturer}\n"
    "Tilausrivi: {item_number}\n"
    "Suoritettava viimeistään: {due_date}"
)

DEFAULTS: dict[str, Any] = {
    # Fixed ERP values (the ERP's own IDs). Empty means "placeholder".
    "company_id": None,
    "type_id": None,
    "salesperson_id": None,
    # Supplier names on the order that mean "normal case, use the default payer".
    "own_company_names": [],
    # Supplier name contains `match` -> invoice goes to `payer_id`.
    "payer_rules": [],
    # Text templates. Placeholders are listed on the Settings page.
    "title_template": "{store_name} / {short_fault}",
    "description_template": "{order_date} {store_code_alt} {order_number} {contact_name} - {remark}",
    "store_code_alt_prefix": "FI",
    "additional_info_template": DEFAULT_ADDITIONAL_INFO,
    "include_contact_person": True,
    # Daily summary and data retention
    "cutoff_time": "15:30",
    "retention_days": 0,
    # AI settings ("" = use the value from the .env file)
    "llm_provider": "",
    "llm_model": "",
    "text_method": "text",  # text | layout | vision
    "prompt_variant": "v2",  # v1 | v2 | v3
    # Exports
    "csv_delimiter": ";",
}

EDITABLE_KEYS = list(DEFAULTS.keys())


def get_settings(db: Session, workspace_id: int) -> dict[str, Any]:
    values = copy.deepcopy(DEFAULTS)
    for row in db.query(Setting).filter(Setting.workspace_id == workspace_id):
        if row.key in values:
            values[row.key] = row.value
    return values


def save_settings(db: Session, workspace_id: int, updates: dict[str, Any]) -> None:
    for key, value in updates.items():
        if key not in DEFAULTS:
            continue
        row = db.get(Setting, (workspace_id, key))
        if row is None:
            db.add(Setting(workspace_id=workspace_id, key=key, value=value))
        else:
            row.value = value
    db.commit()


def has_settings(db: Session, workspace_id: int) -> bool:
    return db.query(Setting).filter(Setting.workspace_id == workspace_id).first() is not None


def parse_settings_json(text: str) -> dict[str, Any]:
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("Settings file must contain a JSON object")
    return {k: v for k, v in data.items() if k in DEFAULTS}


def load_settings_file(path: str | Path) -> dict[str, Any]:
    return parse_settings_json(Path(path).read_text(encoding="utf-8"))
