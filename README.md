# OrderBridge

OrderBridge reads service order PDFs and turns them into work orders for an ERP
system. Users upload a PDF, check the result on one screen, and download a
JSON/CSV file (or copy the fields one by one) to enter into the ERP.

It was built by **GPT Lab (Tampere University)** for a pilot with a maintenance
company that receives Lidl Finland service orders and uses the **Allteq** ERP.
The code is general: each client format is a *profile*. The first profile is
`lidl_allteq` (Lidl order PDF in German or Finnish → Allteq `POST /api/activity`).

*Suomeksi: [README.fi.md](README.fi.md)*

## What it does

1. **Upload** one or many PDFs (drag and drop).
2. **Read** each PDF twice:
   - a **rule-based reader** that reads text next to known labels (it never guesses), and
   - an optional **AI reader** (OpenRouter cloud models or a local model).
   If they disagree on a number or code, the order is flagged for review.
3. **Apply business rules**: store code → ERP customer (from the customer list),
   supplier → payer (e.g. HSM orders are invoiced to HSM), title/description templates.
4. **Check**: formats, missing fields, unknown store, unknown supplier, duplicates.
5. **Review screen**: PDF on the left, ERP fields on the right with copy buttons,
   reasons for review at the top, history at the bottom.
6. **Download** JSON (Allteq API body) or CSV, one order or many at once.
7. **Daily summary** with a cut-off time (default 15:30) and "entered in Allteq" tracking.

The pilot never connects to the ERP or to email. People stay in control.

## Quick start (your own computer)

You need **Python 3.11+**.

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate    macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env          # Windows: copy .env.example .env
uvicorn app.main:app --reload
```

Open http://localhost:8000. On the first start you create the admin user.

Then, as admin, go to **Settings**:

1. Upload the **customer list** (Excel exported from the ERP).
2. Set **payer rules** and **your company names**, or import a settings file.
3. Optional: choose an **AI** provider (see below).

### With Docker

```bash
cp .env.example .env
docker compose up --build
```

Data is kept in `./data`.

## AI models

AI is optional. With `LLM_PROVIDER=off` everything runs on rules only.

| Provider | Set in `.env` |
|---|---|
| OpenRouter (cloud) | `LLM_PROVIDER=openrouter`, `OPENROUTER_API_KEY=...`, `OPENROUTER_MODEL=...` |
| Local (Ollama, vLLM, LM Studio) | `LLM_PROVIDER=local`, `LOCAL_LLM_BASE_URL=...`, `LOCAL_LLM_MODEL=...` |

Settings → AI lets an admin switch provider, model, reading method
(text / layout / page images) and prompt version without a restart, and test the connection.
See [docs/LOCAL_MODELS.md](docs/LOCAL_MODELS.md).

## Comparing models

```bash
python -m eval.run_eval --data private_data/examples --truth private_data/ground_truth \
  --customers private_data/customers.xlsx --settings private_data/settings_scanding.json \
  --models openrouter:openai/gpt-4o-mini,local:qwen2.5:7b --methods text,layout --prompts v1,v2,v3
```

This writes an HTML/CSV report to `eval/results/`. See [docs/EVALUATION.md](docs/EVALUATION.md).

## Real data stays private

- Real PDFs, customer lists and answer keys go in `private_data/` (git-ignored).
- `scripts/check_private_data.py` blocks PDFs, Excel files, `.env` and `@lidl.fi`
  addresses from being committed. It runs in CI. To run it before each commit:
  `pip install pre-commit && pre-commit install`.
- Tests use **synthetic** orders in `tests/fixtures/` (made with `scripts/make_fake_orders.py`).

## Tests

```bash
pip install -r requirements-dev.txt
pytest -q
```

## Project layout

```
app/
  main.py               web app start
  config.py             .env settings
  db.py                 database tables (SQLite)
  auth.py               passwords, sessions, CSRF, login throttling
  customers.py          customer list import
  settings_store.py     settings edited on the Settings page
  pipeline/             PDF reading, merging rules + AI, background worker
  profiles/lidl_allteq/ rules reader, AI prompts, checks, Allteq output
  llm/client.py         OpenRouter / local model client
  web/                  pages (routes)
  templates/ static/    HTML, CSS, JS (no build step)
  i18n/                 fi.json, en.json
eval/                   model comparison tool
scripts/                fake order generator, private data guard
tests/                  pytest + synthetic fixtures
docs/                   architecture, evaluation, local models, workflow
```

More: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) · [docs/FIELD_MAPPING.md](docs/FIELD_MAPPING.md) · [docs/WORKFLOW.md](docs/WORKFLOW.md)

## License

Apache License 2.0 — see [LICENSE](LICENSE). PDF libraries were chosen to fit this
license (pdfplumber: MIT, pypdfium2: Apache-2.0/BSD). PyMuPDF is intentionally not
used because it is AGPL.
