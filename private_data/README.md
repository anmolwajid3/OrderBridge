# private_data/ — real customer files (never committed)

Everything in this folder except this README is ignored by git.

Put here, on your own computer only:

- `examples/` — real order PDFs (e.g. `PO2009990101.PDF`)
- `ground_truth/` — answer key, one JSON per PDF (same name, `.json`)
- `customers.xlsx` — the customer list exported from the ERP
- `settings_<client>.json` — the client's settings (payer rules, templates, IDs)

Run the evaluation:

```
python -m eval.run_eval --data private_data/examples --truth private_data/ground_truth \
    --customers private_data/customers.xlsx --settings private_data/settings_scanding.json
```
