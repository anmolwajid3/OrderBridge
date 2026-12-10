"""Shared helpers for the web pages: templates, language, time formatting."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from fastapi import Request
from fastapi.templating import Jinja2Templates

from ..auth import get_csrf_token
from ..config import config
from ..i18n import LANGUAGES, reason_text, translate

templates = Jinja2Templates(directory=str(Path(__file__).resolve().parent.parent / "templates"))
TZ = ZoneInfo(config.timezone)


def request_language(request: Request, user=None) -> str:
    if user is not None and getattr(user, "language", "") in LANGUAGES:
        return user.language
    cookie = request.cookies.get("lang")
    if cookie in LANGUAGES:
        return cookie
    return config.default_language if config.default_language in LANGUAGES else "fi"


def to_local(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(TZ)


def fmt_dt(dt: datetime | None, with_date: bool = True) -> str:
    local = to_local(dt)
    if local is None:
        return ""
    time_part = f"{local:%H}.{local:%M}"
    return f"{local.day}.{local.month}.{local.year} {time_part}" if with_date else time_part


def fmt_date(dt: datetime | None) -> str:
    local = to_local(dt)
    return f"{local.day}.{local.month}.{local.year}" if local else ""


def render(request: Request, template: str, user=None, status_code: int = 200, **ctx: Any):
    lang = request_language(request, user)

    def t(key: str, **params) -> str:
        return translate(lang, key, **params)

    context = {
        "request": request,
        "user": user,
        "lang": lang,
        "languages": LANGUAGES,
        "t": t,
        "reason_text": lambda r: reason_text(lang, r),
        "csrf_token": get_csrf_token(request),
        "app_name": config.app_name,
        "fmt_dt": fmt_dt,
        "fmt_date": fmt_date,
        "path": request.url.path,
    }
    context.update(ctx)
    return templates.TemplateResponse(request, template, context, status_code=status_code)
