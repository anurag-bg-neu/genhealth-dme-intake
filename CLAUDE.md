# DME Order Intake: agent guide

FastAPI + SQLModel + SQLite, managed with uv. User guide: `README.md`. Plan: `docs/plan.md`. Requirements: `docs/requirements.md`. Decisions: `docs/decisions.md`. Exported agent sessions: `docs/agent-sessions/`.

## Commands

```bash
uv sync                               # install
cp .env.example .env                  # then fill GEMINI_API_KEY (JWT_SECRET may stay empty)
uv run uvicorn app.main:app --reload  # run, Swagger UI at http://127.0.0.1:8000/docs
uv run pytest                         # tests (offline, in-memory DB)
uv run ruff check                     # lint
uv run ruff format                    # format
```

Done check before every commit: `uv run ruff check` and `uv run pytest` both pass.

## Layout

- `app/config.py`: `Settings` (env + `.env`). An empty `JWT_SECRET` becomes a random secret.
- `app/factory.py`: `create_app(settings, reader=None)`. `app/main.py` is the only module that reads real settings.
- `app/db.py`: engine and session dependency.
- `app/models.py`: `User`, `Order`, API schemas, `derive_status`.
- `app/security.py`: password hashing, JWT, `get_current_user`.
- `app/validators.py`: name, DOB and NPI checks, `IssueCode`, `validate_fields`. Invalid means `None` plus an issue, never a repair.
- `app/extraction.py`: `PdfReader` protocol, `GeminiReader` (prompt, JSON schema, 60 s timeout, one retry on 429/5xx) and the 502/503/504 errors.
- `app/upload.py`: PDF checks (magic bytes, 14 MB, 50 pages, encrypted) and turning an extraction into values plus issues.
- `app/routers/`: `auth` (register, token) and `orders` (CRUD, upload).
- `app/errors.py`: every error body is `{code, detail}`.
- `samples/sample_dme_order.pdf`: the manual upload check (expected result in `README.md`).

## Rules

- **Never read `.env`**, in any way (Read, cat, grep, a script, a subagent). Use `.env.example` for the variable names.
- **Never edit a test to make it pass.** Fix the code. Change a test only when the requirement changed, and say so.
- **No patient data in logs**: no names, DOB, NPI, evidence text or PDF content. Log order IDs, status and issue codes only. Error responses never echo request input.
- **Tests never hit the network or read `.env`.** Build settings with `Settings(_env_file=None, ...)` and use the `client` fixture. `tests/conftest.py` clears the env vars, blocks sockets and gives each test a fresh in-memory DB. Mock Gemini, never call it.
- **Test isolation**: tests must not depend on each other or on run order. No shared state between tests, and never import `app.main` in tests.
- Every order query is scoped by `owner_id`. Another user's order returns 404, not 403.
- `status` and `issues` are server-derived, never client-writable.
- **README describes only tested behavior.** When behavior changes, update `README.md` (endpoints, errors, issue codes, test count) in the same commit. The real-Gemini sample result is the one manual check: say so where it is described.
