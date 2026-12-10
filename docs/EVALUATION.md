# Evaluating models

The work order asks which model (local or cloud) works best, measured by:

| Metric | How the tool measures it |
|---|---|
| Success rate | orders where every checked field is correct (`system_success`) |
| Field-level accuracy | weighted share of correct fields; payer ×3, orderer/order number/store/supplier ×2 |
| Exception detection | `flag_correct`: "needs review" raised exactly when something was wrong |
| Processing time | `avg_ms` (whole pipeline) and `avg_ai_ms` (model only) |
| Cost | `total_cost_usd` as reported by OpenRouter (local = 0) |

There are two accuracy numbers:

- **system**: the final result after rules + AI + business rules. This is what users get.
- **AI**: what the model read on its own. Use this to compare models fairly,
  because rules already get most fixed fields right.

## Answer key

One JSON file per PDF with the same name:

```json
{
  "pdf": "PO2009990101.PDF",
  "expected": {
    "order_number": "2009990101", "your_reference": "2009990101",
    "order_date": "03.03.2026", "store_code": "FI9001",
    "customer_subscriber_id": 91001, "customer_payer_id": 90001,
    "supplier_name": "HSM GmbH + Co. KG", "contact_name": "Testi Henkilö",
    "lin": "1009990101", "serial_number": "990101",
    "item_number": "150000090101", "remark": "…"
  },
  "expected_status": "ready"
}
```

`customer_payer_id: null` means "leave empty" (the store's default payer).

## Running

Rules-only baseline (no AI needed):

```
python -m eval.run_eval --data private_data/examples --truth private_data/ground_truth \
  --customers private_data/customers.xlsx --settings private_data/settings_scanding.json
```

Full grid:

```
python -m eval.run_eval ... \
  --models openrouter:openai/gpt-4o-mini,openrouter:google/gemini-2.0-flash-001,local:qwen2.5:7b \
  --methods text,layout,vision --prompts v1,v2,v3 --repeat 3
```

Or describe runs in a file (`eval/runs.example.json`) and pass `--runs`.

The report is `eval/results/<time>/report.html`, with `summary.csv`,
`details.csv` and `raw.json` next to it. Results are git-ignored because they
contain real data.

## Try it on the synthetic orders

```
python -m eval.run_eval --data tests/fixtures/orders --truth tests/fixtures/ground_truth \
  --customers tests/fixtures/customers_fake.xlsx --settings tests/fixtures/settings_fake.json
```

## Honest limits

With five real example orders, results are indicative only: one wrong field
changes accuracy by several percentage points. Asking the client for more
orders (20–50) would make the comparison much more reliable.
