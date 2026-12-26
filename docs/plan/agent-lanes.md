# Parallel lanes

Split for when several people or agents work at once. No two lanes own the same
file. A lane that needs a change elsewhere asks the owner through the contract.

| Lane | Owns | Depends on | Contract it provides |
|---|---|---|---|
| A Data and tenancy | `backend/app/db/`, `backend/app/models/`, `backend/alembic/`, `backend/tests/postgres/`, `docker/scripts/` | none | `get_db_with_org`, `org_session()`, `platform_session()`; numbered migrations |
| B Async and messaging | `backend/app/tasks/`, `backend/app/celery_app.py`, `backend/app/domain/`, new `backend/app/messaging/` | A for tables and `org_session()` | `publish(session, event)` writes to the outbox; task names and payload schemas |
| C AI pipeline | `backend/app/core/{ai,pipeline,knowledge,memory,optimization,validation}/`, `services/reranker/`, `backend/evals/` | A for the vector table; B calls `KnowledgeEngine` | `ResponsePipeline.run` and `run_stream` event shapes; `KnowledgeEngine.replace_source()` |
| D API and auth | `backend/app/api/`, `backend/app/schemas/`, `backend/app/core/{security,net,billing}/`, `backend/app/main.py`, `sdk/` | A, C | `openapi.json`, checked in CI |
| E Frontend and widget | `frontend/`, `widget/` | D's `openapi.json` | none |
| F Platform and CI | `.github/`, `docker/` except `docker/scripts/`, `render.yaml`, `backend/Dockerfile`, `backend/requirements*`, `load-tests/`, `docs/operations/` | none | Image build, services available in CI |

Shared files with one writer at a time: `docs/plan/STATUS.md` (own row only),
`backend/app/core/config.py` (owned by D; others request a setting).

## Merge order

1. F: locked dependencies and PostgreSQL in CI. Everything else is tested on it.
2. A: row-level security and session context.
3. D and C in parallel: auth fixes; retrieval fixes.
4. B: needs A's tables and C's `replace_source`.
5. E: after D's contract is stable for the page in question.

Migrations are numbered by lane A only. Two branches that each add a migration
produce two Alembic heads; CI runs `alembic heads` and fails on more than one.

## Handover

Each lane works on its own branch, updates its own STATUS row, and reports: the
commit, tests run with results, tests not run, and contract changes. A lane is
finished when the exit test in STATUS passes after merging, not before.
