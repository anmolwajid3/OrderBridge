"""Orders: upload, list, review/edit, downloads, daily summary."""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from collections import OrderedDict
from datetime import date, datetime, time, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse, RedirectResponse, Response
from sqlalchemy import or_

from ..auth import admin_user, current_user, verify_csrf
from ..config import config
from ..customers import make_lookup
from ..db import AuditLog, Customer, Order, SessionLocal, User, utcnow
from ..pipeline import run
from ..pipeline.pdf_text import is_pdf, page_count, render_page_png
from ..profiles.lidl_allteq import DISPLAY_FIELDS
from ..profiles.lidl_allteq.output import ERP_FIELDS, clean_body, csv_row, to_csv, to_int
from ..settings_store import get_settings
from ..i18n import translate
from .common import TZ, render, request_language, to_local

router = APIRouter()

STATUSES = ["processing", "review", "ready", "entered", "failed"]
EDITABLE_TEXT = ["Title", "Description", "YourReference", "AdditionalInformation"]
EDITABLE_INT = ["CustomerSubscriberId", "CustomerPayerId"]


def _redirect(url: str) -> RedirectResponse:
    return RedirectResponse(url, status_code=303)


def _get_order(db, user: User, order_id: int) -> Order:
    order = db.get(Order, order_id)
    if order is None or order.workspace_id != user.workspace_id:
        raise HTTPException(status_code=404, detail="Order not found")
    return order


def _audit(db, user: User | None, order_id: int | None, action: str, **details: Any) -> None:
    db.add(
        AuditLog(
            workspace_id=user.workspace_id if user else 0,
            order_id=order_id,
            user_id=user.id if user else None,
            username=user.username if user else "",
            action=action,
            details=details,
        )
    )


def _flash(request: Request, key: str, **params: Any) -> None:
    request.session.setdefault("flash", []).append({"key": key, "params": params})


def _pop_flash(request: Request) -> list[dict]:
    return request.session.pop("flash", [])


def _safe_filename(name: str, default: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", name or "").strip("._")
    return cleaned or default


def _order_dict(order: Order) -> dict[str, Any]:
    return {
        "id": order.id,
        "status": order.status,
        "review_reasons": "; ".join(r.get("code", "") for r in order.review_reasons or []),
        "store_name": order.store_name,
        "fields": order.fields or {},
        "output": order.output or {},
    }


# ------------------------------------------------------------------ upload

@router.post("/orders/upload", dependencies=[Depends(verify_csrf)])
async def upload(request: Request, files: list[UploadFile] = File(...), user: User = Depends(current_user)):
    created, errors = [], []
    limit = config.max_upload_mb * 1024 * 1024
    for upload_file in files:
        name = upload_file.filename or "order.pdf"
        data = await upload_file.read(limit + 1)
        if len(data) > limit:
            errors.append({"filename": name, "error": "error.file_too_large"})
            continue
        if not is_pdf(data):
            errors.append({"filename": name, "error": "error.not_pdf"})
            continue
        stored = f"{uuid.uuid4().hex}.pdf"
        (config.files_dir / stored).write_bytes(data)
        with SessionLocal() as db:
            order = Order(
                workspace_id=user.workspace_id,
                uploaded_by=user.id,
                filename=name[:300],
                stored_name=stored,
                file_sha256=hashlib.sha256(data).hexdigest(),
                status="processing",
            )
            db.add(order)
            db.flush()
            _audit(db, user, order.id, "uploaded", filename=name)
            db.commit()
            created.append(order.id)
        run.submit(order.id)

    if "application/json" in request.headers.get("accept", ""):
        lang = request_language(request, user)
        for err in errors:
            err["error_text"] = translate(lang, err["error"], filename=err["filename"], mb=config.max_upload_mb)
        return JSONResponse({"created": created, "errors": errors})
    if created:
        _flash(request, "msg.uploaded", count=len(created))
    for err in errors:
        _flash(request, err["error"], filename=err["filename"])
    return _redirect("/orders")


# ------------------------------------------------------------------ list

def _parse_day(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _local_day_bounds(day: date) -> tuple[datetime, datetime]:
    start = datetime.combine(day, time(0, 0), tzinfo=TZ).astimezone(timezone.utc).replace(tzinfo=None)
    return start, start + timedelta(days=1)


@router.get("/")
def home():
    return _redirect("/orders")


@router.get("/orders")
def orders_page(
    request: Request,
    status: str = "",
    q: str = "",
    day: str = "",
    user: User = Depends(current_user),
):
    with SessionLocal() as db:
        query = db.query(Order).filter(Order.workspace_id == user.workspace_id)
        if status == "open":
            query = query.filter(Order.status.in_(["review", "ready", "processing", "failed"]))
        elif status in STATUSES:
            query = query.filter(Order.status == status)
        selected_day = _parse_day(day)
        if selected_day:
            start, end = _local_day_bounds(selected_day)
            query = query.filter(Order.uploaded_at >= start, Order.uploaded_at < end)
        if q.strip():
            like = f"%{q.strip()}%"
            query = query.filter(
                or_(
                    Order.order_number.like(like),
                    Order.store_code.like(like),
                    Order.store_name.like(like),
                    Order.filename.like(like),
                    Order.supplier.like(like),
                )
            )
        orders = query.order_by(Order.uploaded_at.desc()).limit(500).all()
        counts = {
            s: db.query(Order).filter(Order.workspace_id == user.workspace_id, Order.status == s).count()
            for s in STATUSES
        }
    groups: "OrderedDict[str, list[Order]]" = OrderedDict()
    for order in orders:
        local = to_local(order.uploaded_at)
        groups.setdefault(f"{local.day}.{local.month}.{local.year}", []).append(order)
    return render(
        request,
        "orders.html",
        user=user,
        groups=groups,
        counts=counts,
        status=status,
        q=q,
        day=day,
        flashes=_pop_flash(request),
        processing_ids=[o.id for o in orders if o.status == "processing"],
        max_upload_mb=config.max_upload_mb,
    )


@router.get("/api/orders/status")
def orders_status(ids: str = "", user: User = Depends(current_user)):
    wanted = [int(i) for i in ids.split(",") if i.strip().isdigit()][:200]
    with SessionLocal() as db:
        rows = db.query(Order).filter(Order.workspace_id == user.workspace_id, Order.id.in_(wanted)).all()
        return {str(o.id): o.status for o in rows}


# ------------------------------------------------------------------ detail

@router.get("/orders/{order_id}")
def order_page(order_id: int, request: Request, user: User = Depends(current_user)):
    with SessionLocal() as db:
        order = _get_order(db, user, order_id)
        settings = get_settings(db, user.workspace_id)
        find_customer, customers_loaded = make_lookup(db, user.workspace_id)
        customer = None
        sub_id = (order.output or {}).get("CustomerSubscriberId")
        if sub_id:
            c = db.query(Customer).filter(Customer.workspace_id == user.workspace_id, Customer.erp_id == sub_id).first()
            customer = c
        history = (
            db.query(AuditLog)
            .filter(AuditLog.workspace_id == user.workspace_id, AuditLog.order_id == order.id)
            .order_by(AuditLog.created_at.desc())
            .limit(50)
            .all()
        )
        customers = (
            db.query(Customer).filter(Customer.workspace_id == user.workspace_id).order_by(Customer.code).all()
        )
        names = {u.id: u.username for u in db.query(User).filter(User.workspace_id == user.workspace_id)}
    placeholders = [k for k in ("company_id", "type_id", "salesperson_id") if not settings.get(k)]
    sources = (order.llm_result or {}).get("sources") or {}
    return render(
        request,
        "order_detail.html",
        user=user,
        order=order,
        out=order.output or {},
        clean=json.dumps(clean_body(order.output or {}), ensure_ascii=False, indent=2),
        display_fields=[f for f in DISPLAY_FIELDS if (order.fields or {}).get(f)],
        sources=sources,
        history=history,
        customers=customers,
        customer=customer,
        placeholders=placeholders,
        names=names,
        flashes=_pop_flash(request),
        ai_meta=(order.llm_result or {}).get("meta") or {},
        page_count=min(_page_count(order), 10),
    )


@router.get("/orders/{order_id}/status")
def order_status(order_id: int, user: User = Depends(current_user)):
    with SessionLocal() as db:
        order = _get_order(db, user, order_id)
        return {"id": order.id, "status": order.status}


@router.post("/orders/{order_id}/save", dependencies=[Depends(verify_csrf)])
async def save_order(order_id: int, request: Request, user: User = Depends(current_user)):
    form = await request.form()
    with SessionLocal() as db:
        order = _get_order(db, user, order_id)
        if order.status in ("processing",):
            raise HTTPException(status_code=409, detail="Order is still being processed")
        body = dict(order.output or {})
        changes = {}
        for key in EDITABLE_TEXT:
            if key in form:
                new = str(form.get(key, "")).replace("\r\n", "\n").strip()
                if new != (body.get(key) or ""):
                    changes[key] = {"old": body.get(key) or "", "new": new}
                    body[key] = new
        for key in EDITABLE_INT:
            if key in form:
                raw = str(form.get(key, "")).strip()
                new_val = to_int(raw)
                if raw and new_val is None:
                    _flash(request, "error.not_a_number", field=key)
                    continue
                if new_val != body.get(key):
                    changes[key] = {"old": body.get(key), "new": new_val}
                    body[key] = new_val
        contact = {
            "Name": str(form.get("contact_name", "")).strip(),
            "PhoneNumber": str(form.get("contact_phone", "")).strip(),
            "Email": str(form.get("contact_email", "")).strip(),
        }
        old_contact = (body.get("ContactPersons") or [{}])[0] if body.get("ContactPersons") else {}
        if any(k in form for k in ("contact_name", "contact_phone", "contact_email")):
            new_contacts = [contact] if contact["Name"] else []
            if (new_contacts[0] if new_contacts else {}) != (old_contact or {}):
                changes["ContactPersons"] = {"old": old_contact, "new": contact if new_contacts else {}}
                body["ContactPersons"] = new_contacts
        if "CustomerSubscriberId" in changes:
            c = db.query(Customer).filter(
                Customer.workspace_id == user.workspace_id, Customer.erp_id == body.get("CustomerSubscriberId")
            ).first()
            order.store_name = c.name if c else ""
            if c:
                order.store_code = c.code
        order.output = body
        if changes:
            order.edited = True
            _audit(db, user, order.id, "edited", changes=changes)
        if form.get("action") == "save_checked" and order.status in ("review", "ready", "failed"):
            order.status = "ready"
            order.checked_by = user.id
            _audit(db, user, order.id, "checked")
        db.commit()
    _flash(request, "msg.saved")
    return _redirect(f"/orders/{order_id}")


@router.post("/orders/{order_id}/entered", dependencies=[Depends(verify_csrf)])
def mark_entered(
    order_id: int,
    request: Request,
    undo: str = Form(""),
    return_to: str = Form(""),
    user: User = Depends(current_user),
):
    with SessionLocal() as db:
        order = _get_order(db, user, order_id)
        if undo:
            order.status = "ready" if not order.review_reasons or order.checked_by else "review"
            order.entered_at = None
            order.entered_by = None
            _audit(db, user, order.id, "entered_undone")
        elif order.status in ("ready", "review"):
            order.status = "entered"
            order.entered_at = utcnow()
            order.entered_by = user.id
            _audit(db, user, order.id, "entered")
        db.commit()
    safe_return = return_to if return_to.startswith("/") and not return_to.startswith("//") else ""
    return _redirect(safe_return or f"/orders/{order_id}")


@router.post("/orders/{order_id}/reprocess", dependencies=[Depends(verify_csrf)])
def reprocess(order_id: int, request: Request, user: User = Depends(current_user)):
    with SessionLocal() as db:
        order = _get_order(db, user, order_id)
        order.status = "processing"
        _audit(db, user, order.id, "reprocess")
        db.commit()
    run.submit(order_id)
    _flash(request, "msg.reprocessing")
    return _redirect(f"/orders/{order_id}")


@router.post("/orders/{order_id}/delete", dependencies=[Depends(verify_csrf)])
def delete_order(order_id: int, request: Request, user: User = Depends(admin_user)):
    with SessionLocal() as db:
        order = _get_order(db, user, order_id)
        (config.files_dir / order.stored_name).unlink(missing_ok=True)
        _audit(db, user, order.id, "deleted", order_number=order.order_number, filename=order.filename)
        db.delete(order)
        db.commit()
    _flash(request, "msg.deleted")
    return _redirect("/orders")


# ------------------------------------------------------------------ downloads

@router.get("/orders/{order_id}/pdf")
def order_pdf(order_id: int, user: User = Depends(current_user)):
    with SessionLocal() as db:
        order = _get_order(db, user, order_id)
        path = config.files_dir / order.stored_name
        if not path.is_file():
            raise HTTPException(status_code=404, detail="File has been deleted")
        filename = _safe_filename(order.filename, f"order-{order.id}.pdf")
    return Response(
        path.read_bytes(),
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="{filename}"', "Cache-Control": "private, no-store"},
    )


@router.get("/orders/{order_id}/page/{page}.png")
def order_page_image(order_id: int, page: int, user: User = Depends(current_user)):
    """PDF page as an image: works in every browser (some do not show PDFs inline)."""
    with SessionLocal() as db:
        order = _get_order(db, user, order_id)
        path = config.files_dir / order.stored_name
    if not path.is_file():
        raise HTTPException(status_code=404, detail="File has been deleted")
    png = render_page_png(str(path), page)
    if png is None:
        raise HTTPException(status_code=404, detail="No such page")
    return Response(png, media_type="image/png", headers={"Cache-Control": "private, max-age=3600"})


def _page_count(order: Order) -> int:
    path = config.files_dir / order.stored_name
    return page_count(str(path)) if path.is_file() else 0


def _download_name(order: Order, ext: str) -> str:
    base = order.order_number or f"order-{order.id}"
    return _safe_filename(f"{base}.{ext}", f"order.{ext}")


@router.get("/orders/{order_id}/json")
def order_json(order_id: int, user: User = Depends(current_user)):
    with SessionLocal() as db:
        order = _get_order(db, user, order_id)
        _audit(db, user, order.id, "downloaded", format="json")
        db.commit()
        body = json.dumps(clean_body(order.output or {}), ensure_ascii=False, indent=2)
        name = _download_name(order, "json")
    return Response(body, media_type="application/json",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.get("/orders/{order_id}/csv")
def order_csv(order_id: int, user: User = Depends(current_user)):
    with SessionLocal() as db:
        order = _get_order(db, user, order_id)
        settings = get_settings(db, user.workspace_id)
        _audit(db, user, order.id, "downloaded", format="csv")
        db.commit()
        data = to_csv([csv_row(_order_dict(order))], settings.get("csv_delimiter", ";"))
        name = _download_name(order, "csv")
    return Response(data, media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


def _select_orders(db, user: User, ids: str, day: str, status: str, use_cutoff: bool = False) -> list[Order]:
    query = db.query(Order).filter(Order.workspace_id == user.workspace_id)
    wanted = [int(i) for i in ids.split(",") if i.strip().isdigit()]
    if wanted:
        query = query.filter(Order.id.in_(wanted))
    selected_day = _parse_day(day)
    if selected_day:
        if use_cutoff:
            start, end = summary_window(selected_day, get_settings(db, user.workspace_id).get("cutoff_time"))
        else:
            start, end = _local_day_bounds(selected_day)
        query = query.filter(Order.uploaded_at >= start, Order.uploaded_at < end)
    if status in STATUSES:
        query = query.filter(Order.status == status)
    query = query.filter(Order.status.in_(["ready", "review", "entered"]))
    return query.order_by(Order.uploaded_at).all()


@router.get("/export")
def bulk_export(
    fmt: str = "csv",
    ids: str = "",
    day: str = "",
    status: str = "",
    window: str = "",
    user: User = Depends(current_user),
):
    with SessionLocal() as db:
        orders = _select_orders(db, user, ids, day, status, use_cutoff=window == "cutoff")
        settings = get_settings(db, user.workspace_id)
        _audit(db, user, None, "bulk_download", format=fmt, count=len(orders))
        db.commit()
        stamp = day or utcnow().strftime("%Y-%m-%d")
        if fmt == "json":
            data = json.dumps([clean_body(o.output or {}) for o in orders], ensure_ascii=False, indent=2)
            return Response(data, media_type="application/json",
                            headers={"Content-Disposition": f'attachment; filename="orders-{stamp}.json"'})
        data = to_csv([csv_row(_order_dict(o)) for o in orders], settings.get("csv_delimiter", ";"))
    return Response(data, media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="orders-{stamp}.csv"'})


# ------------------------------------------------------------------ daily summary

def summary_window(day: date, cutoff: str | None) -> tuple[datetime, datetime]:
    """Orders received after yesterday's cut-off and up to today's cut-off."""
    try:
        hh, mm = (int(p) for p in (cutoff or "15:30").replace(".", ":").split(":", 1))
    except ValueError:
        hh, mm = 15, 30
    end_local = datetime.combine(day, time(hh, mm), tzinfo=TZ)
    start_local = end_local - timedelta(days=1)
    to_utc = lambda d: d.astimezone(timezone.utc).replace(tzinfo=None)  # noqa: E731
    return to_utc(start_local), to_utc(end_local)


def current_summary_day(cutoff: str | None, now: datetime | None = None) -> date:
    """The summary 'day' an order arriving now belongs to.

    After the cut-off (e.g. 15:30) new orders count toward tomorrow's summary,
    so the page must open on tomorrow, otherwise evening uploads look missing.
    """
    now = now or datetime.now(TZ)
    try:
        hh, mm = (int(p) for p in (cutoff or "15:30").replace(".", ":").split(":", 1))
    except ValueError:
        hh, mm = 15, 30
    today = now.date()
    return today + timedelta(days=1) if (now.hour, now.minute) >= (hh, mm) else today


@router.get("/summary")
def summary_page(request: Request, day: str = "", user: User = Depends(current_user)):
    with SessionLocal() as db:
        settings = get_settings(db, user.workspace_id)
        selected = _parse_day(day) or current_summary_day(settings.get("cutoff_time"))
        start, end = summary_window(selected, settings.get("cutoff_time"))
        orders = (
            db.query(Order)
            .filter(Order.workspace_id == user.workspace_id, Order.uploaded_at >= start, Order.uploaded_at < end)
            .order_by(Order.uploaded_at)
            .all()
        )
    counts = {s: sum(1 for o in orders if o.status == s) for s in STATUSES}
    return render(
        request,
        "summary.html",
        user=user,
        orders=orders,
        counts=counts,
        day=selected.isoformat(),
        prev_day=(selected - timedelta(days=1)).isoformat(),
        next_day=(selected + timedelta(days=1)).isoformat(),
        window_start=start.replace(tzinfo=timezone.utc),
        window_end=end.replace(tzinfo=timezone.utc),
        cutoff=settings.get("cutoff_time") or "15:30",
    )
