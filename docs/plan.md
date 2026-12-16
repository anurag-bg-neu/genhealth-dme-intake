# Plan

~3h total. Each phase ends in a commit. Requirement numbers refer to [requirements.md](requirements.md).

| Phase | Time | Scope | Reqs |
|---|---|---|---|
| P0 | done | Brief, sample, agent guardrails | — |
| P1 Docs | 10m | requirements, plan, decisions | 8, 9 |
| P2 Scaffold + auth + CRUD | 50m | uv/ruff/pytest, `app/` layout, JWT auth, owner-scoped Order CRUD, tests | 1, 4 |
| P3 Validators | 25m | Name/DOB/NPI checks, issue codes, derived status, unit tests | 3 |
| P4 Upload + extraction | 40m | `POST /orders/upload`, Gemini structured output (value, evidence, page), validate, save, mocked test | 2 |
| P5 Harden | 20m | Error codes, upload limits, 503 on missing key, PHI-free logging, timeouts | 6 |
| P6 Review | 15m | Self/agent review pass, fix findings, `ruff check` + `pytest` green | all |
| P7 README + submit | 20m | README (`uv run uvicorn app.main:app`, curl with the sample), export agent sessions, fresh-clone check | 5, 10 |

Done check for every phase: `uv run ruff check` and `uv run pytest` pass before the commit.

Cut list if time is short: PATCH re-validation, list pagination.
