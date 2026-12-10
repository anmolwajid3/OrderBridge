"""Tiny translation helper. Texts live in fi.json and en.json."""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

LANGUAGES = {"fi": "Suomi", "en": "English"}
_DIR = Path(__file__).parent


@lru_cache(maxsize=None)
def _catalog(lang: str) -> dict[str, str]:
    path = _DIR / f"{lang}.json"
    if not path.is_file():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def translate(lang: str, key: str, **params) -> str:
    text = _catalog(lang).get(key) or _catalog("en").get(key) or key
    if params:
        try:
            return text.format(**params)
        except (KeyError, IndexError, ValueError):
            return text
    return text


def reason_text(lang: str, reason: dict) -> str:
    """Review reasons are stored as {"code": ..., "params": {...}}."""
    params = dict(reason.get("params") or {})
    if "field" in params:  # show a readable field name instead of the code
        params["field"] = translate(lang, f"field.{params['field']}")
    return translate(lang, f"reason.{reason.get('code', 'unknown')}", **params)
