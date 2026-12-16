# Requirements

Source: [brief.md](brief.md). Order = 5 nullable fields (`patient_first_name`, `patient_last_name`, `patient_dob`, `provider_name`, `provider_npi`) + `status` (`complete` | `needs_review`) + `issues` (`[{field, code, raw_value, evidence, page}]`).

| # | Requirement (from brief) | How we meet it | Verified by |
|---|---|---|---|
| 1 | CRUD on an Order, saved to a DB | `POST/GET/GET list/PATCH/DELETE /orders`, SQLModel + SQLite | pytest CRUD tests |
| 2 | Upload a PDF and extract patient first/last name, DOB, provider name and NPI (scans, faxes, multi-page) | `POST /orders/upload` sends the PDF bytes to Gemini (native PDF input, no OCR step) and gets structured JSON with value, evidence and page per field. Creates an Order. | Test with mocked Gemini, plus a manual run on `samples/sample_dme_order.pdf` |
| 3 | Check values before saving, don't guess missing fields | Deterministic validators (names, DOB, NPI Luhn with the `80840` prefix). A missing or invalid value is stored as null, with an issue that keeps the raw value. Any issue → `needs_review`. | Validator unit tests |
| 4 | Auth, each user sees only their own orders | Register/login → JWT bearer. Every query is scoped by `owner_id`. Another user's order → 404. | Cross-user test |
| 5 | Runs locally by following the README | `uv sync`, copy `.env.example`, `uv run uvicorn app.main:app`, curl walkthrough | Fresh-clone dry run |
| 6 | Production-ready MVP | Consistent JSON errors `{code, detail}` (400/401/404/413/415/422/502/503). No PHI in logs (IDs, status and issue codes only). Upload limits: PDF magic bytes, 14 MB, page cap. Missing `GEMINI_API_KEY` → 503 at request time (the app still boots). | A test per error code, plus a log-capture test |
| 7 | API in Python (frontend, if any, in JS/TS) | Python only, no frontend. Swagger `/docs` is the UI. | n/a |
| 8 | Commit as you go | One commit per phase in [plan.md](plan.md) | `git log` |
| 9 | 3-hour timebox | Timed phases in [plan.md](plan.md) | Phase times |
| 10 | Exported agent sessions | Export the Claude Code sessions (`/export`) into `docs/agent-sessions/` | P7 checklist |
