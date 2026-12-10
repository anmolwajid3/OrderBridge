"""Profile: Lidl Finland service order PDF -> Allteq work order.

`process()` is a pure function (no database), which makes it easy to test
and to reuse from the evaluation tool.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Callable

from ...llm.client import ChatModel, LLMError
from ...pipeline.merge import merge
from ...pipeline.pdf_text import PdfDocument, read_pdf, render_pages_png
from . import output, prompts, rules, validate

PROFILE_ID = "lidl_allteq"
PROFILE_NAME = "Lidl service order → Allteq"

FIXED_FIELDS = ["order_number", "order_date", "store_code", "item_number", "lin", "serial_number",
                "contact_email", "due_date", "supplier_name"]
FREE_FIELDS = ["contact_name", "contact_phone", "remark", "device_model", "problem_type", "inventory_type",
               "service_street", "service_postal_code", "service_city"]
AI_OWNED_FIELDS = ["short_fault", "manufacturer"]
CRITICAL_FIELDS = ["order_number", "store_code", "supplier_name", "order_date"]

# Shown on the review screen (in this order) as "Extracted from the PDF"
DISPLAY_FIELDS = [
    "order_number", "order_date", "store_code", "supplier_name", "manufacturer", "contact_name",
    "contact_email", "contact_phone", "item_number", "device_model", "lin", "serial_number",
    "inventory_type", "problem_type", "service_street", "service_postal_code", "service_city",
    "due_date", "remark", "short_fault", "invoice_recipient", "document_language",
]

TEMPLATE_PLACEHOLDERS = sorted(set(DISPLAY_FIELDS) | {"store_name", "store_code_alt", "gl_account",
                                                     "internal_order_number", "order_type"})


@dataclass
class ProcessResult:
    status: str  # ready | review
    reasons: list[dict] = field(default_factory=list)
    fields: dict[str, str] = field(default_factory=dict)
    evidence: dict[str, str] = field(default_factory=dict)
    sources: dict[str, str] = field(default_factory=dict)
    rule_fields: dict[str, str] = field(default_factory=dict)
    ai_fields: dict[str, Any] = field(default_factory=dict)
    ai_meta: dict[str, Any] = field(default_factory=dict)
    disagreements: list[dict] = field(default_factory=list)
    customer: dict | None = None
    output: dict[str, Any] = field(default_factory=dict)
    duration_ms: int = 0


def run_ai(doc: PdfDocument, pdf_bytes: bytes, model: ChatModel, method: str, variant: str) -> tuple[dict, dict]:
    system = prompts.system_prompt(variant)
    if method == "vision":
        resp = model.complete_json(system, prompts.VISION_USER_PROMPT, images=render_pages_png(pdf_bytes))
    else:
        text = doc.layout_text if method == "layout" else doc.plain_text
        resp = model.complete_json(system, prompts.user_text_prompt(text))
    meta = {
        "model": resp.model,
        "latency_ms": resp.latency_ms,
        "prompt_tokens": resp.prompt_tokens,
        "completion_tokens": resp.completion_tokens,
        "cost_usd": resp.cost_usd,
        "method": method,
        "prompt_variant": variant,
    }
    return resp.data, meta


def process(
    pdf_bytes: bytes,
    settings: dict,
    find_customer: Callable[[str], dict | None],
    customers_loaded: bool,
    model: ChatModel | None = None,
    method: str = "text",
    variant: str = "v2",
) -> ProcessResult:
    start = time.monotonic()
    doc = read_pdf(pdf_bytes)
    rule_res = rules.read(doc)
    result = ProcessResult(status="review", rule_fields=dict(rule_res.fields), evidence=dict(rule_res.evidence))
    reasons: list[dict] = list(rule_res.notes)

    if any(r["code"] == "unknown_document" for r in reasons):
        result.reasons = reasons
        result.fields = dict(rule_res.fields)
        result.duration_ms = int((time.monotonic() - start) * 1000)
        return result

    # --- AI reader
    ai_fields: dict[str, Any] | None = None
    if model is not None:
        try:
            ai_fields, result.ai_meta = run_ai(doc, pdf_bytes, model, method, variant)
            result.ai_fields = ai_fields
        except LLMError as exc:
            reasons.append(validate.reason("ai_failed", error=str(exc)[:300]))
        except Exception as exc:  # never let the AI break processing
            reasons.append(validate.reason("ai_failed", error=f"{type(exc).__name__}: {exc}"[:300]))

    merged = merge(rule_res.fields, ai_fields, FIXED_FIELDS, FREE_FIELDS, AI_OWNED_FIELDS, CRITICAL_FIELDS)
    fields = merged.fields
    fields["store_code"] = rules.normalize_store_code(fields.get("store_code", ""))
    result.sources = merged.sources
    result.disagreements = merged.disagreements
    for d in merged.disagreements:
        reasons.append(validate.reason("ai_disagrees", field=d["field"], rules=d["rules"], ai=d["ai"]))
    for name in merged.ai_only:
        reasons.append(validate.reason("ai_only", field=name))
    uncertain = [u for u in (ai_fields or {}).get("uncertain_fields") or [] if isinstance(u, str)]
    uncertain = [u for u in uncertain if u in CRITICAL_FIELDS]
    if uncertain:
        reasons.append(validate.reason("ai_uncertain", fields=", ".join(uncertain)))

    # --- checks and business rules
    reasons.extend(validate.check_formats(fields))
    customer = find_customer(fields.get("store_code", "")) if fields.get("store_code") else None
    reasons.extend(validate.check_customer(fields, customer, customers_loaded))
    payer_id, payer_reason, manufacturer_hint = validate.decide_payer(fields.get("supplier_name", ""), settings)
    if payer_reason:
        reasons.append(payer_reason)
    if not fields.get("manufacturer") and manufacturer_hint:
        fields["manufacturer"] = manufacturer_hint
        result.sources["manufacturer"] = "rules"

    result.fields = fields
    result.customer = customer
    result.output = output.build_erp_body(fields, customer, payer_id, settings)
    result.reasons = _dedupe(reasons)
    result.status = "review" if result.reasons else "ready"
    result.duration_ms = int((time.monotonic() - start) * 1000)
    return result


def _dedupe(reasons: list[dict]) -> list[dict]:
    seen, out = set(), []
    for r in reasons:
        key = (r.get("code"), tuple(sorted((r.get("params") or {}).items())))
        if key not in seen:
            seen.add(key)
            out.append(r)
    return out
