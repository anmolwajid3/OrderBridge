"""Model comparison tool.

Runs every combination of model x reading method x prompt version over a
folder of order PDFs, compares the results with an answer key and writes an
HTML + CSV report.

Example (rules-only baseline, needs no AI):
    python -m eval.run_eval --data private_data/examples --truth private_data/ground_truth \
        --customers private_data/customers.xlsx --settings private_data/settings_scanding.json

Compare models:
    python -m eval.run_eval ... --models openrouter:openai/gpt-4o-mini,local:qwen2.5:7b \
        --methods text,layout --prompts v1,v2,v3

Results go to eval/results/<timestamp>/ (git-ignored: they contain real data).
"""

from __future__ import annotations

import argparse
import csv
import html
import json
import statistics
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.customers import parse_customer_file  # noqa: E402
from app.llm.client import LLMError, build_model  # noqa: E402
from app.pipeline.merge import normalize  # noqa: E402
from app.profiles.lidl_allteq import process  # noqa: E402
from app.profiles.lidl_allteq.rules import normalize_store_code  # noqa: E402
from app.settings_store import DEFAULTS, load_settings_file  # noqa: E402

# field -> weight. Payer, orderer and order/store numbers matter most (work order, section 5).
WEIGHTS = {
    "customer_payer_id": 3,
    "customer_subscriber_id": 2,
    "order_number": 2,
    "store_code": 2,
    "supplier_name": 2,
    "your_reference": 1,
    "order_date": 1,
    "contact_name": 1,
    "lin": 1,
    "serial_number": 1,
    "item_number": 1,
    "remark": 1,
}
AI_FIELDS = ["order_number", "order_date", "store_code", "supplier_name", "contact_name", "lin",
             "serial_number", "item_number", "remark"]


def values_match(name: str, got: Any, want: Any) -> bool:
    if want is None or want == "":
        return got in (None, "")
    if got is None:
        return False
    if name == "store_code":
        return normalize_store_code(str(got)) == normalize_store_code(str(want))
    if name == "contact_name":  # "Testi Henkilö" == "Henkilö Testi"
        return sorted(normalize(p) for p in str(got).split()) == sorted(normalize(p) for p in str(want).split())
    if isinstance(want, int):
        try:
            return int(got) == want
        except (TypeError, ValueError):
            return False
    return normalize(str(got)) == normalize(str(want))


@dataclass
class RunSpec:
    name: str
    provider: str
    model: str = ""
    method: str = "text"
    prompt: str = "v2"


@dataclass
class OrderResult:
    run: str
    order: str
    status: str
    reasons: list[str]
    system_ok: dict[str, bool]
    ai_ok: dict[str, bool]
    duration_ms: int
    ai_latency_ms: int | None
    cost_usd: float | None
    error: str = ""
    details: dict[str, Any] = field(default_factory=dict)


def system_values(result) -> dict[str, Any]:
    f, out = result.fields, result.output
    return {
        "order_number": f.get("order_number"),
        "order_date": f.get("order_date"),
        "store_code": f.get("store_code"),
        "supplier_name": f.get("supplier_name"),
        "contact_name": f.get("contact_name"),
        "lin": f.get("lin"),
        "serial_number": f.get("serial_number", ""),
        "item_number": f.get("item_number"),
        "remark": f.get("remark"),
        "customer_subscriber_id": out.get("CustomerSubscriberId"),
        "customer_payer_id": out.get("CustomerPayerId"),
        "your_reference": out.get("YourReference"),
    }


def run_one(spec: RunSpec, pdf: Path, truth: dict, settings: dict, find_customer, loaded: bool) -> OrderResult:
    expected = truth["expected"]
    model = None
    error = ""
    try:
        model = build_model(spec.provider, spec.model)
    except LLMError as exc:
        error = str(exc)
    result = process(pdf.read_bytes(), settings, find_customer, loaded, model=model, method=spec.method,
                     variant=spec.prompt)
    got = system_values(result)
    system_ok = {k: values_match(k, got.get(k), expected.get(k)) for k in WEIGHTS if k in expected}
    ai_ok: dict[str, bool] = {}
    if result.ai_fields:
        ai_ok = {k: values_match(k, result.ai_fields.get(k, ""), expected.get(k)) for k in AI_FIELDS if k in expected}
    reasons = [r["code"] for r in result.reasons]
    if any(r == "ai_failed" for r in reasons) and not error:
        error = next(r["params"].get("error", "") for r in result.reasons if r["code"] == "ai_failed")
    return OrderResult(
        run=spec.name,
        order=pdf.stem,
        status=result.status,
        reasons=reasons,
        system_ok=system_ok,
        ai_ok=ai_ok,
        duration_ms=result.duration_ms,
        ai_latency_ms=(result.ai_meta or {}).get("latency_ms"),
        cost_usd=(result.ai_meta or {}).get("cost_usd"),
        error=error,
        details={"system": got, "ai": result.ai_fields, "expected": expected},
    )


def weighted(ok: dict[str, bool]) -> float:
    total = sum(WEIGHTS.get(k, 1) for k in ok)
    return sum(WEIGHTS.get(k, 1) for k, v in ok.items() if v) / total if total else 0.0


def summarize(spec: RunSpec, rows: list[OrderResult], expected_status: dict[str, str]) -> dict[str, Any]:
    n = len(rows)
    success = sum(1 for r in rows if all(r.system_ok.values()))
    flag_ok = 0
    for r in rows:
        needs_review = (not all(r.system_ok.values())) or expected_status.get(r.order) == "review"
        flag_ok += int((r.status == "review") == needs_review)
    ai_rows = [r for r in rows if r.ai_ok]
    costs = [r.cost_usd for r in rows if r.cost_usd is not None]
    return {
        "run": spec.name,
        "provider": spec.provider,
        "model": spec.model or "-",
        "method": spec.method if spec.provider not in ("off", "") else "-",
        "prompt": spec.prompt if spec.provider not in ("off", "") else "-",
        "orders": n,
        "system_success": f"{success}/{n}",
        "system_field_accuracy": round(statistics.mean(weighted(r.system_ok) for r in rows) * 100, 1) if rows else 0,
        "ai_field_accuracy": round(statistics.mean(weighted(r.ai_ok) for r in ai_rows) * 100, 1) if ai_rows else None,
        "flag_correct": f"{flag_ok}/{n}",
        "ready": sum(1 for r in rows if r.status == "ready"),
        "avg_ms": int(statistics.mean(r.duration_ms for r in rows)) if rows else 0,
        "avg_ai_ms": int(statistics.mean(r.ai_latency_ms for r in rows if r.ai_latency_ms)) if any(r.ai_latency_ms for r in rows) else None,
        "total_cost_usd": round(sum(costs), 5) if costs else None,
        "errors": sum(1 for r in rows if r.error),
    }


def parse_models(text: str) -> list[tuple[str, str]]:
    out = []
    for item in [x.strip() for x in text.split(",") if x.strip()]:
        provider, _, model = item.partition(":")
        out.append((provider, model))
    return out


def build_specs(args) -> list[RunSpec]:
    specs = [RunSpec(name="rules-only", provider="off")] if not args.no_baseline else []
    if args.runs:
        for item in json.loads(Path(args.runs).read_text(encoding="utf-8")):
            specs.append(RunSpec(**item))
    for provider, model in parse_models(args.models or ""):
        for method in [m.strip() for m in args.methods.split(",") if m.strip()]:
            for prompt in [p.strip() for p in args.prompts.split(",") if p.strip()]:
                short = model.split("/")[-1] if model else provider
                specs.append(RunSpec(name=f"{provider}:{short}|{method}|{prompt}", provider=provider, model=model,
                                     method=method, prompt=prompt))
    return specs


def write_report(out_dir: Path, summaries: list[dict], rows: list[OrderResult]) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    with (out_dir / "summary.csv").open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(summaries[0].keys()))
        writer.writeheader()
        writer.writerows(summaries)
    with (out_dir / "details.csv").open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(["run", "order", "status", "field", "system_correct", "ai_correct", "system_value", "ai_value", "expected"])
        for r in rows:
            for k in WEIGHTS:
                if k not in r.system_ok:
                    continue
                writer.writerow([r.run, r.order, r.status, k, r.system_ok.get(k), r.ai_ok.get(k, ""),
                                 r.details["system"].get(k), (r.details["ai"] or {}).get(k, ""),
                                 r.details["expected"].get(k)])
    (out_dir / "raw.json").write_text(json.dumps([r.__dict__ for r in rows], ensure_ascii=False, indent=1, default=str),
                                      encoding="utf-8")

    def cell(v: Any) -> str:
        return "–" if v is None else html.escape(str(v))

    head = "".join(f"<th>{html.escape(k)}</th>" for k in summaries[0])
    body = "".join("<tr>" + "".join(f"<td>{cell(v)}</td>" for v in s.values()) + "</tr>" for s in summaries)
    fields = list(WEIGHTS)
    per_field = []
    for s in summaries:
        rs = [r for r in rows if r.run == s["run"]]
        tds = []
        for k in fields:
            vals = [r.system_ok.get(k) for r in rs if k in r.system_ok]
            ai_vals = [r.ai_ok.get(k) for r in rs if k in r.ai_ok]
            sys_txt = f"{sum(vals)}/{len(vals)}" if vals else "–"
            ai_txt = f" <span class=ai>AI {sum(ai_vals)}/{len(ai_vals)}</span>" if ai_vals else ""
            tds.append(f"<td>{sys_txt}{ai_txt}</td>")
        per_field.append(f"<tr><td>{html.escape(s['run'])}</td>{''.join(tds)}</tr>")
    order_rows = "".join(
        f"<tr><td>{html.escape(r.run)}</td><td>{html.escape(r.order)}</td><td>{r.status}</td>"
        f"<td>{html.escape(', '.join(r.reasons))}</td>"
        f"<td>{html.escape(', '.join(k for k, v in r.system_ok.items() if not v)) or '✓'}</td>"
        f"<td>{html.escape(r.error[:120])}</td></tr>"
        for r in rows
    )
    page = f"""<!doctype html><meta charset=utf-8><title>OrderBridge evaluation</title>
<style>body{{font:14px system-ui;margin:2rem;color:#1b2230}}table{{border-collapse:collapse;margin:1rem 0 2rem}}
td,th{{border:1px solid #ddd;padding:4px 8px;text-align:left;vertical-align:top}}th{{background:#f4f5f7}}
.ai{{color:#5b3b9a;font-size:12px}}.note{{color:#667085;max-width:60rem}}</style>
<h1>OrderBridge – model evaluation</h1>
<p class=note>Generated {datetime.now():%Y-%m-%d %H:%M}. <b>system</b> = final result (rules + AI + business rules).
<b>AI</b> = what the model read on its own, before cross-checking. Accuracy is weighted (payer ×3; orderer, order number,
store and supplier ×2). <b>flag_correct</b> = the "needs review" flag was raised exactly when something was wrong.
With only a handful of example orders the numbers are indicative, not statistically reliable.</p>
<h2>Runs</h2><table><tr>{head}</tr>{body}</table>
<h2>Per field (correct / orders)</h2><table><tr><th>run</th>{''.join(f'<th>{k}</th>' for k in fields)}</tr>{''.join(per_field)}</table>
<h2>Per order</h2><table><tr><th>run</th><th>order</th><th>status</th><th>review reasons</th><th>wrong fields</th><th>error</th></tr>{order_rows}</table>"""
    (out_dir / "report.html").write_text(page, encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--data", required=True, help="folder with order PDFs")
    p.add_argument("--truth", required=True, help="folder with answer key JSON files (one per PDF)")
    p.add_argument("--customers", help="customer list (.xlsx/.csv)")
    p.add_argument("--settings", help="settings JSON (payer rules, templates)")
    p.add_argument("--models", default="", help="comma list provider:model, e.g. openrouter:openai/gpt-4o-mini,local:qwen2.5:7b")
    p.add_argument("--methods", default="text", help="text,layout,vision")
    p.add_argument("--prompts", default="v2", help="v1,v2,v3")
    p.add_argument("--runs", help="JSON file with a list of runs (name, provider, model, method, prompt)")
    p.add_argument("--repeat", type=int, default=1, help="repeat each AI run N times (models vary slightly)")
    p.add_argument("--no-baseline", action="store_true", help="skip the rules-only baseline")
    p.add_argument("--out", default=str(ROOT / "eval" / "results"), help="output folder")
    args = p.parse_args(argv)

    settings = dict(DEFAULTS)
    if args.settings:
        settings.update(load_settings_file(args.settings))
    customers = parse_customer_file(args.customers, Path(args.customers).read_bytes()) if args.customers else []
    by_code = {c["code"]: c for c in customers}
    find_customer = lambda code: by_code.get(normalize_store_code(code))  # noqa: E731

    truth_dir = Path(args.truth)
    pdfs = sorted(x for x in Path(args.data).iterdir() if x.suffix.lower() == ".pdf")
    cases = []
    for pdf in pdfs:
        tfile = truth_dir / f"{pdf.stem}.json"
        if tfile.is_file():
            cases.append((pdf, json.loads(tfile.read_text(encoding="utf-8"))))
        else:
            print(f"! no answer key for {pdf.name}, skipped")
    if not cases:
        print("No PDFs with answer keys found.")
        return 1
    expected_status = {pdf.stem: t.get("expected_status", "ready") for pdf, t in cases}

    specs = build_specs(args)
    all_rows: list[OrderResult] = []
    summaries = []
    for spec in specs:
        repeats = 1 if spec.provider in ("off", "") else max(1, args.repeat)
        rows = []
        for rep in range(repeats):
            for pdf, truth in cases:
                print(f"[{spec.name}{f' #{rep + 1}' if repeats > 1 else ''}] {pdf.name} ...", end=" ", flush=True)
                t0 = time.monotonic()
                row = run_one(spec, pdf, truth, settings, find_customer, bool(customers))
                wrong = [k for k, v in row.system_ok.items() if not v]
                print(f"{row.status} ({int((time.monotonic() - t0) * 1000)} ms){' wrong: ' + ','.join(wrong) if wrong else ''}"
                      f"{' ERROR: ' + row.error[:80] if row.error else ''}")
                rows.append(row)
        all_rows.extend(rows)
        summaries.append(summarize(spec, rows, expected_status))

    out_dir = Path(args.out) / datetime.now().strftime("%Y%m%d-%H%M%S")
    write_report(out_dir, summaries, all_rows)
    print("\nSummary:")
    for s in summaries:
        print(f"  {s['run']:<45} success {s['system_success']:<6} system {s['system_field_accuracy']}%  "
              f"AI {s['ai_field_accuracy'] if s['ai_field_accuracy'] is not None else '-'}%  flags {s['flag_correct']}")
    print(f"\nReport: {out_dir / 'report.html'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
