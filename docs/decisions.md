# Decisions

Short ADR-style entries: decision, then why and the trade-off.

1. **FastAPI + SQLModel + SQLite + uv.** Few moving parts, runs locally with no services. SQLite won't handle concurrent writers at scale.
2. **Create tables on startup, no Alembic.** Fine for an MVP. Migrations are the first step toward production.
3. **Gemini reads the PDF directly** (`google-genai`, model from `GEMINI_MODEL`, default `gemini-3.1-flash-lite`). It handles scans, faxes and multi-page files without Tesseract. Trade-off: PHI goes to a third-party API, which needs a BAA in production.
4. **The LLM extracts, code validates.** The model returns raw value, evidence and page. Python decides whether a value is valid. LLM output is never trusted as validated.
5. **Null instead of guessing.** A missing or invalid value is stored as null. The raw value survives in `issues[].raw_value` for a reviewer.
6. **Closed set of issue codes:** `missing`, `invalid_format`, `invalid_npi_checksum`, `implausible_date` (DOB in the future or age over 120), `ambiguous` (conflicting values across pages).
7. **`status` is derived.** `complete` only when all 5 fields are present and there are no issues, otherwise `needs_review`. A PATCH re-validates the edited fields and recomputes the status.
8. **`issues` is a JSON column on Order.** It's simple and read together with the order, with no need to query it on its own.
9. **JWT auth** (HS256, `JWT_SECRET` from env) with hashed passwords. Ownership is enforced in the query. Another user's order returns 404, not 403, so nothing leaks.
10. **Upload limits:** PDF only (magic bytes), 14 MB cap (Gemini's inline-request limit), page cap. The PDF is not stored after extraction (less PHI at rest).
11. **Tests mock Gemini.** pytest is offline and deterministic. The real sample is checked by hand.
12. **Secrets in `.env`** (gitignored) with a committed `.env.example`. Agents are denied `.env` reads (`.claude/settings.json`).
13. **A missing `GEMINI_API_KEY` returns 503 at request time.** No crash at startup, so auth and CRUD still work without a key.
14. **No PHI in logs.** Log order IDs, status and issue codes, never values or evidence.
15. **Run with `uv run uvicorn app.main:app`.** A plain ASGI server with no extra CLI dependency.
