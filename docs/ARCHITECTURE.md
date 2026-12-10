# How OrderBridge works (plain language)

## The big picture

```
 PDF upload ──► store file ──► background worker
                                   │
                                   ▼
                     ┌───────── profile.process() ─────────┐
                     │ 1. read PDF text + word positions   │
                     │ 2. is this a known document?        │
                     │ 3a. rule-based reader               │
                     │ 3b. AI reader (optional)            │
                     │ 4. merge + cross-check              │
                     │ 5. business rules (customer, payer) │
                     │ 6. checks → review reasons          │
                     │ 7. build ERP JSON                   │
                     └─────────────────────────────────────┘
                                   │
                                   ▼
            database: order + status (ready / review) + reasons
                                   │
                                   ▼
          review screen ─► edit ─► download JSON/CSV ─► "entered in Allteq"
```

## Why two readers?

- The **rule-based reader** (`app/profiles/lidl_allteq/rules.py`) uses the
  position of each word on the page. It finds a label such as "LIN:" and reads
  the value next to it, or reads a table column. It can't invent anything, but it
  stops working if the layout changes a lot.
- The **AI reader** (`prompts.py` + `llm/client.py`) is flexible and can also
  write things a rule can't, such as a short Finnish title for the job.
- `pipeline/merge.py` compares them. For numbers and codes (order number, store
  code, LIN, serial) they must agree; otherwise the order is marked **needs review**
  and both values are shown. Rule values win when they disagree, because they are
  literal copies of the PDF.

If the AI is off or fails, the rule reader still produces a result.

## Profiles

A profile is one folder in `app/profiles/`. It knows:

- how to recognise its documents and read them (`rules.py`)
- what to ask the AI (`prompts.py`)
- which checks and business rules apply (`validate.py`)
- how to build the ERP output (`output.py`)

A new client with a different PDF format or ERP means a new profile; the web app,
database, worker and evaluation tool stay the same.

## Settings: two places

| Where | What | Who changes it |
|---|---|---|
| `.env` file | secrets, API keys, model server addresses, data folder | whoever runs the server |
| Settings page (database) | ERP IDs, payer rules, own company names, templates, AI choice, cut-off time, retention | admin user |

## Data

- SQLite database `data/orderbridge.db` with tables: workspaces, users,
  settings, customers, orders, audit_log.
- Uploaded PDFs in `data/files/` under random names.
- Each deployment = one company's workspace, so data is never mixed.

## Security basics

- Login required for everything except `/login`, `/setup`, `/health`.
- Passwords hashed with scrypt; login blocked for 5 minutes after repeated failures.
- CSRF token on every form and upload.
- Admin-only: settings, users, activity log, deleting orders.
- Audit log of uploads, edits, downloads and settings changes.
- Optional automatic deletion of old orders (retention days).

## Things to know

- **PDF rendering is not thread-safe.** All use of pypdfium2 goes through
  `PDFIUM_LOCK` in `pipeline/pdf_text.py`. Without it, two page previews loading
  at the same time can crash the server.
- The worker pool size is `WORKERS` in `.env` (default 2). Orders stuck in
  "processing" after a restart are picked up again automatically.
