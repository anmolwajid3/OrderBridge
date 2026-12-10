"""Login, logout, first-run setup, language switch and own account."""

from __future__ import annotations

from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse

from ..auth import (
    current_user,
    hash_password,
    password_problem,
    throttle,
    verify_csrf,
    verify_password,
)
from ..db import AuditLog, SessionLocal, User, Workspace, utcnow
from ..i18n import LANGUAGES
from .common import render

router = APIRouter()


def _no_users() -> bool:
    with SessionLocal() as db:
        return db.query(User).first() is None


def _redirect(url: str) -> RedirectResponse:
    return RedirectResponse(url, status_code=303)


@router.get("/login")
def login_page(request: Request):
    if _no_users():
        return _redirect("/setup")
    if request.session.get("user_id"):
        return _redirect("/orders")
    return render(request, "login.html")


@router.post("/login", dependencies=[Depends(verify_csrf)])
def login_submit(request: Request, username: str = Form(""), password: str = Form("")):
    ip = request.client.host if request.client else "?"
    username = username.strip()
    if throttle.is_blocked(username, ip):
        return render(request, "login.html", error="error.too_many_attempts", username=username, status_code=429)
    with SessionLocal() as db:
        user = db.query(User).filter(User.username == username).first()
        if user is None or not user.is_active or not verify_password(password, user.password_hash):
            throttle.failure(username, ip)
            return render(request, "login.html", error="error.bad_login", username=username, status_code=401)
        throttle.success(username, ip)
        user.last_login_at = utcnow()
        db.add(AuditLog(workspace_id=user.workspace_id, user_id=user.id, username=user.username, action="login"))
        db.commit()
        csrf = request.session.get("csrf")
        request.session.clear()
        request.session["user_id"] = user.id
        if csrf:
            request.session["csrf"] = csrf
    return _redirect("/orders")


@router.post("/logout", dependencies=[Depends(verify_csrf)])
def logout(request: Request):
    request.session.clear()
    return _redirect("/login")


@router.get("/setup")
def setup_page(request: Request):
    if not _no_users():
        return _redirect("/login")
    return render(request, "setup.html")


@router.post("/setup", dependencies=[Depends(verify_csrf)])
def setup_submit(
    request: Request,
    username: str = Form(""),
    password: str = Form(""),
    password2: str = Form(""),
    workspace_name: str = Form(""),
):
    if not _no_users():
        return _redirect("/login")
    username = username.strip()
    error = None
    if not username:
        error = "error.username_required"
    elif password != password2:
        error = "error.passwords_differ"
    else:
        error = password_problem(password)
    if error:
        return render(request, "setup.html", error=error, username=username, workspace_name=workspace_name,
                      status_code=400)
    with SessionLocal() as db:
        ws = db.query(Workspace).first()
        if workspace_name.strip():
            ws.name = workspace_name.strip()
        user = User(workspace_id=ws.id, username=username, password_hash=hash_password(password), is_admin=True)
        db.add(user)
        db.commit()
        request.session["user_id"] = user.id
    return _redirect("/orders")


@router.get("/lang/{code}")
def switch_language(code: str, request: Request):
    # Go back to the same page, but only ever to a path on this site.
    parts = urlsplit(request.headers.get("referer") or "")
    target = parts.path or "/orders"
    if parts.query:
        target += "?" + parts.query
    if not target.startswith("/") or target.startswith("//"):
        target = "/orders"
    response = _redirect(target)
    if code in LANGUAGES:
        response.set_cookie("lang", code, max_age=3600 * 24 * 365, samesite="lax")
        user_id = request.session.get("user_id")
        if user_id:
            with SessionLocal() as db:
                user = db.get(User, user_id)
                if user:
                    user.language = code
                    db.commit()
    return response


@router.get("/account")
def account_page(request: Request, user: User = Depends(current_user)):
    return render(request, "account.html", user=user)


@router.post("/account/password", dependencies=[Depends(verify_csrf)])
def change_password(
    request: Request,
    current: str = Form(""),
    new: str = Form(""),
    new2: str = Form(""),
    user: User = Depends(current_user),
):
    error = None
    if not verify_password(current, user.password_hash):
        error = "error.bad_current_password"
    elif new != new2:
        error = "error.passwords_differ"
    else:
        error = password_problem(new)
    if error:
        return render(request, "account.html", user=user, error=error, status_code=400)
    with SessionLocal() as db:
        u = db.get(User, user.id)
        u.password_hash = hash_password(new)
        db.add(AuditLog(workspace_id=u.workspace_id, user_id=u.id, username=u.username, action="password_changed"))
        db.commit()
    return render(request, "account.html", user=user, message="msg.password_changed")
