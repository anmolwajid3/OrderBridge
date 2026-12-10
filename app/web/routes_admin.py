"""Admin pages: settings, customer list, users, audit log, AI connection test."""

from __future__ import annotations

import json
import re

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from fastapi.responses import RedirectResponse, Response

from ..auth import admin_user, hash_password, password_problem, verify_csrf
from ..config import config
from ..customers import CustomerImportError, parse_customer_file, replace_customers
from ..db import AuditLog, Customer, SessionLocal, User
from ..llm.client import LLMError, available_providers, build_model
from ..profiles.lidl_allteq import TEMPLATE_PLACEHOLDERS
from ..profiles.lidl_allteq.prompts import PROMPT_VARIANTS
from ..settings_store import DEFAULTS, get_settings, parse_settings_json, save_settings

router = APIRouter()


def _redirect(url: str) -> RedirectResponse:
    return RedirectResponse(url, status_code=303)


def _flash(request: Request, key: str, **params) -> None:
    request.session.setdefault("flash", []).append({"key": key, "params": params})


def _audit(db, user: User, action: str, **details) -> None:
    db.add(AuditLog(workspace_id=user.workspace_id, user_id=user.id, username=user.username,
                    action=action, details=details))


# ------------------------------------------------------------------ settings

@router.get("/settings")
def settings_page(request: Request, q: str = "", user: User = Depends(admin_user)):
    from .common import render

    with SessionLocal() as db:
        settings = get_settings(db, user.workspace_id)
        query = db.query(Customer).filter(Customer.workspace_id == user.workspace_id)
        total = query.count()
        if q.strip():
            like = f"%{q.strip()}%"
            query = query.filter((Customer.code.like(like)) | (Customer.name.like(like)))
        customers = query.order_by(Customer.code).limit(50).all()
    return render(
        request,
        "settings.html",
        user=user,
        s=settings,
        customers=customers,
        customer_total=total,
        q=q,
        providers=available_providers(),
        env_provider=config.llm_provider,
        prompt_variants=PROMPT_VARIANTS,
        placeholders=TEMPLATE_PLACEHOLDERS,
        flashes=request.session.pop("flash", []),
        payer_rules_text="\n".join(
            f"{r.get('match', '')} = {r.get('payer_id', '')}" + (f" = {r['payer_name']}" if r.get("payer_name") else "")
            for r in settings.get("payer_rules") or []
        ),
        own_names_text="\n".join(settings.get("own_company_names") or []),
    )


def _parse_payer_rules(text: str) -> list[dict]:
    """One rule per line:  <supplier text> = <payer id> [= <payer name>]"""
    rules = []
    for line in text.splitlines():
        parts = [p.strip() for p in line.split("=")]
        if len(parts) < 2 or not parts[0]:
            continue
        if not parts[1].isdigit():
            raise ValueError(line)
        rule = {"match": parts[0], "payer_id": int(parts[1])}
        if len(parts) > 2 and parts[2]:
            rule["payer_name"] = parts[2]
        rules.append(rule)
    return rules


def _optional_int(value: str) -> int | None:
    value = (value or "").strip()
    if not value:
        return None
    if not value.isdigit():
        raise ValueError(value)
    return int(value)


@router.post("/settings", dependencies=[Depends(verify_csrf)])
async def settings_save(request: Request, user: User = Depends(admin_user)):
    form = await request.form()
    updates: dict = {}
    try:
        for key in ("company_id", "type_id", "salesperson_id"):
            updates[key] = _optional_int(str(form.get(key, "")))
        updates["payer_rules"] = _parse_payer_rules(str(form.get("payer_rules", "")))
        updates["own_company_names"] = [
            line.strip() for line in str(form.get("own_company_names", "")).splitlines() if line.strip()
        ]
        updates["retention_days"] = _optional_int(str(form.get("retention_days", ""))) or 0
    except ValueError as exc:
        _flash(request, "error.invalid_value", value=str(exc))
        return _redirect("/settings")

    for key in ("title_template", "description_template", "additional_info_template", "store_code_alt_prefix"):
        if key in form:
            updates[key] = str(form.get(key, "")).replace("\r\n", "\n")
    cutoff = str(form.get("cutoff_time", "15:30")).strip().replace(".", ":")
    if not re.fullmatch(r"([01]?\d|2[0-3]):[0-5]\d", cutoff):
        _flash(request, "error.invalid_value", value=cutoff)
        return _redirect("/settings")
    updates["cutoff_time"] = cutoff
    updates["include_contact_person"] = form.get("include_contact_person") == "on"
    provider = str(form.get("llm_provider", ""))
    updates["llm_provider"] = provider if provider in ("", "off", "openrouter", "local") else ""
    updates["llm_model"] = str(form.get("llm_model", "")).strip()
    method = str(form.get("text_method", "text"))
    updates["text_method"] = method if method in ("text", "layout", "vision") else "text"
    variant = str(form.get("prompt_variant", "v2"))
    updates["prompt_variant"] = variant if variant in PROMPT_VARIANTS else "v2"
    delimiter = str(form.get("csv_delimiter", ";"))
    updates["csv_delimiter"] = delimiter if delimiter in (";", ",", "\t") else ";"

    with SessionLocal() as db:
        save_settings(db, user.workspace_id, updates)
        _audit(db, user, "settings_changed", keys=sorted(updates))
        db.commit()
    _flash(request, "msg.settings_saved")
    return _redirect("/settings")


@router.post("/settings/customers", dependencies=[Depends(verify_csrf)])
async def customers_upload(request: Request, file: UploadFile = File(...), user: User = Depends(admin_user)):
    data = await file.read(10 * 1024 * 1024)
    try:
        customers = parse_customer_file(file.filename or "", data)
    except CustomerImportError as exc:
        _flash(request, str(exc))
        return _redirect("/settings#customers")
    except Exception as exc:  # broken file
        _flash(request, "error.customer_file_broken", error=str(exc)[:200])
        return _redirect("/settings#customers")
    with SessionLocal() as db:
        count = replace_customers(db, user.workspace_id, customers)
        _audit(db, user, "customers_imported", count=count, filename=file.filename)
        db.commit()
    _flash(request, "msg.customers_imported", count=count)
    return _redirect("/settings#customers")


@router.get("/settings/export")
def settings_export(user: User = Depends(admin_user)):
    with SessionLocal() as db:
        settings = get_settings(db, user.workspace_id)
    data = json.dumps(settings, ensure_ascii=False, indent=2)
    return Response(data, media_type="application/json",
                    headers={"Content-Disposition": 'attachment; filename="orderbridge-settings.json"'})


@router.post("/settings/import", dependencies=[Depends(verify_csrf)])
async def settings_import(request: Request, file: UploadFile = File(...), user: User = Depends(admin_user)):
    try:
        updates = parse_settings_json((await file.read(1024 * 1024)).decode("utf-8"))
    except Exception as exc:
        _flash(request, "error.settings_file_broken", error=str(exc)[:200])
        return _redirect("/settings")
    with SessionLocal() as db:
        save_settings(db, user.workspace_id, updates)
        _audit(db, user, "settings_imported", keys=sorted(updates))
        db.commit()
    _flash(request, "msg.settings_imported", count=len(updates))
    return _redirect("/settings")


@router.post("/settings/reset-templates", dependencies=[Depends(verify_csrf)])
def reset_templates(request: Request, user: User = Depends(admin_user)):
    keys = ("title_template", "description_template", "additional_info_template", "store_code_alt_prefix")
    with SessionLocal() as db:
        save_settings(db, user.workspace_id, {k: DEFAULTS[k] for k in keys})
        _audit(db, user, "templates_reset")
        db.commit()
    _flash(request, "msg.settings_saved")
    return _redirect("/settings#templates")


@router.post("/settings/test-ai", dependencies=[Depends(verify_csrf)])
def test_ai(request: Request, user: User = Depends(admin_user)):
    with SessionLocal() as db:
        settings = get_settings(db, user.workspace_id)
    try:
        model = build_model(settings.get("llm_provider") or "", settings.get("llm_model") or "")
        if model is None:
            _flash(request, "msg.ai_off")
            return _redirect("/settings#ai")
        resp = model.complete_json(
            "Answer with JSON only.", 'Return {"ok": true, "language": "fi"} as a JSON object.'
        )
        _flash(request, "msg.ai_ok", model=resp.model, ms=resp.latency_ms)
    except LLMError as exc:
        _flash(request, "error.ai_test_failed", error=str(exc)[:300])
    except Exception as exc:
        _flash(request, "error.ai_test_failed", error=f"{type(exc).__name__}: {exc}"[:300])
    return _redirect("/settings#ai")


# ------------------------------------------------------------------ users

@router.get("/users")
def users_page(request: Request, user: User = Depends(admin_user)):
    from .common import render

    with SessionLocal() as db:
        users = db.query(User).filter(User.workspace_id == user.workspace_id).order_by(User.username).all()
    return render(request, "users.html", user=user, users=users, flashes=request.session.pop("flash", []))


@router.post("/users", dependencies=[Depends(verify_csrf)])
def create_user(
    request: Request,
    username: str = Form(""),
    display_name: str = Form(""),
    password: str = Form(""),
    is_admin: str = Form(""),
    user: User = Depends(admin_user),
):
    username = username.strip()
    problem = password_problem(password) if username else "error.username_required"
    with SessionLocal() as db:
        if not problem and db.query(User).filter(User.username == username).first():
            problem = "error.username_taken"
        if problem:
            _flash(request, problem)
            return _redirect("/users")
        db.add(User(workspace_id=user.workspace_id, username=username, display_name=display_name.strip(),
                    password_hash=hash_password(password), is_admin=is_admin == "on"))
        _audit(db, user, "user_created", username=username, admin=is_admin == "on")
        db.commit()
    _flash(request, "msg.user_created", username=username)
    return _redirect("/users")


@router.post("/users/{user_id}/update", dependencies=[Depends(verify_csrf)])
def update_user(
    user_id: int,
    request: Request,
    action: str = Form(""),
    password: str = Form(""),
    user: User = Depends(admin_user),
):
    with SessionLocal() as db:
        target = db.get(User, user_id)
        if target is None or target.workspace_id != user.workspace_id:
            return _redirect("/users")
        if target.id == user.id and action in ("deactivate", "remove_admin"):
            _flash(request, "error.cannot_change_self")
            return _redirect("/users")
        if action == "reset_password":
            problem = password_problem(password)
            if problem:
                _flash(request, problem)
                return _redirect("/users")
            target.password_hash = hash_password(password)
        elif action == "deactivate":
            target.is_active = False
        elif action == "activate":
            target.is_active = True
        elif action == "make_admin":
            target.is_admin = True
        elif action == "remove_admin":
            target.is_admin = False
        else:
            return _redirect("/users")
        _audit(db, user, "user_" + action, username=target.username)
        db.commit()
    _flash(request, "msg.user_updated", username=target.username)
    return _redirect("/users")


# ------------------------------------------------------------------ audit

@router.get("/audit")
def audit_page(request: Request, user: User = Depends(admin_user)):
    from .common import render

    with SessionLocal() as db:
        entries = (
            db.query(AuditLog)
            .filter(AuditLog.workspace_id == user.workspace_id)
            .order_by(AuditLog.created_at.desc())
            .limit(300)
            .all()
        )
    return render(request, "audit.html", user=user, entries=entries)
