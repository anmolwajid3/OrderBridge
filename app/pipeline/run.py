"""Runs the profile pipeline for stored orders, in a small background worker pool."""

from __future__ import annotations

import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from typing import Callable

from ..config import config
from ..customers import make_lookup
from ..db import AuditLog, Order, SessionLocal, Workspace, utcnow
from ..llm.client import ChatModel, LLMError, build_model
from ..profiles.registry import get_profile
from ..settings_store import get_settings

log = logging.getLogger(__name__)

_executor: ThreadPoolExecutor | None = None
_model_factory: Callable[[str, str], ChatModel | None] = build_model


def set_model_factory(factory: Callable[[str, str], ChatModel | None]) -> None:
    """Tests use this to plug in a fake model."""
    global _model_factory
    _model_factory = factory


def executor() -> ThreadPoolExecutor:
    global _executor
    if _executor is None:
        _executor = ThreadPoolExecutor(max_workers=max(1, config.workers), thread_name_prefix="orderbridge")
    return _executor


def submit(order_id: int) -> None:
    executor().submit(_safe_process, order_id)


def _safe_process(order_id: int) -> None:
    try:
        process_order(order_id)
    except Exception as exc:  # pragma: no cover - last line of defence
        log.exception("processing failed for order %s", order_id)
        with SessionLocal() as db:
            order = db.get(Order, order_id)
            if order:
                order.status = "failed"
                order.error = f"{type(exc).__name__}: {exc}"
                order.review_reasons = [{"code": "processing_error", "params": {"error": str(exc)[:300]}}]
                db.commit()


def process_order(order_id: int) -> None:
    with SessionLocal() as db:
        order = db.get(Order, order_id)
        if order is None:
            return
        workspace = db.get(Workspace, order.workspace_id)
        settings = get_settings(db, order.workspace_id)
        find_customer, customers_loaded = make_lookup(db, order.workspace_id)
        pdf_path = config.files_dir / order.stored_name
        pdf_bytes = pdf_path.read_bytes()

        model: ChatModel | None = None
        model_error = ""
        try:
            model = _model_factory(settings.get("llm_provider") or "", settings.get("llm_model") or "")
        except LLMError as exc:
            model_error = str(exc)

        profile = get_profile(workspace.profile if workspace else "")
        method = settings.get("text_method") or "text"
        result = profile.process(
            pdf_bytes,
            settings,
            find_customer,
            customers_loaded,
            model=model,
            method=method,
            variant=settings.get("prompt_variant") or "v2",
        )
        reasons = list(result.reasons)
        if model_error:
            reasons.append({"code": "ai_failed", "params": {"error": model_error}})

        # Duplicate check: same order number uploaded before
        number = result.fields.get("order_number", "")
        if number:
            dup = (
                db.query(Order)
                .filter(
                    Order.workspace_id == order.workspace_id,
                    Order.order_number == number,
                    Order.id != order.id,
                )
                .order_by(Order.id)
                .first()
            )
            if dup is not None:
                reasons.append({"code": "duplicate", "params": {"order_id": dup.id, "order_number": number}})

        order.fields = result.fields
        order.evidence = result.evidence
        order.rule_result = result.rule_fields
        order.llm_result = {"fields": result.ai_fields, "meta": result.ai_meta, "sources": result.sources}
        order.disagreements = result.disagreements
        order.output = result.output
        order.order_number = number
        order.store_code = result.fields.get("store_code", "")
        order.store_name = (result.customer or {}).get("name", "")
        order.supplier = result.fields.get("supplier_name", "")
        order.document_language = result.fields.get("document_language", "")
        order.review_reasons = reasons
        order.status = "review" if reasons else "ready"
        order.llm_model = (result.ai_meta or {}).get("model", "")
        order.llm_cost_usd = (result.ai_meta or {}).get("cost_usd")
        order.text_method = method if model else "rules"
        order.processing_ms = result.duration_ms
        order.edited = False
        order.checked_by = None
        order.error = ""
        db.add(AuditLog(workspace_id=order.workspace_id, order_id=order.id, action="processed",
                        details={"status": order.status, "reasons": [r["code"] for r in reasons]}))
        db.commit()


def requeue_unfinished() -> None:
    with SessionLocal() as db:
        ids = [o.id for o in db.query(Order).filter(Order.status == "processing")]
    for order_id in ids:
        submit(order_id)


# ------------------------------------------------------------------ retention

def apply_retention() -> int:
    """Delete orders (and their PDFs) older than the workspace's retention setting."""
    removed = 0
    with SessionLocal() as db:
        for ws in db.query(Workspace).all():
            days = int(get_settings(db, ws.id).get("retention_days") or 0)
            if days <= 0:
                continue
            limit = utcnow() - timedelta(days=days)
            old = db.query(Order).filter(Order.workspace_id == ws.id, Order.uploaded_at < limit).all()
            for order in old:
                (config.files_dir / order.stored_name).unlink(missing_ok=True)
                db.delete(order)
                removed += 1
            if old:
                db.add(AuditLog(workspace_id=ws.id, action="retention_cleanup",
                                details={"deleted": len(old), "days": days}))
        db.commit()
    return removed


def start_retention_thread(interval_s: int = 3600) -> None:
    def loop() -> None:
        while True:
            try:
                apply_retention()
            except Exception:  # pragma: no cover
                log.exception("retention cleanup failed")
            time.sleep(interval_s)

    threading.Thread(target=loop, name="retention", daemon=True).start()
