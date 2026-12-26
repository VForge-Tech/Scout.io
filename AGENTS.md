# AGENTS.md

Entry point for anyone (person or coding agent) working in this repository.
Read this file, then only the document the task needs.

## What this is

Scout.io is a multi-tenant AI knowledge platform. Organizations connect
documents, websites, SQL databases, APIs and Git repositories, create chatbots
over them with policies, and embed a chat widget on their own sites.

## Where the work stands

- Current checkpoint and evidence: [docs/plan/STATUS.md](docs/plan/STATUS.md)
- Goals, phases, risks: [docs/plan/README.md](docs/plan/README.md)
- What exists and what is missing: [docs/plan/gap-analysis.md](docs/plan/gap-analysis.md)
- Why things are the way they are: [docs/decisions/](docs/decisions/)

`docs/roadmap.md` is history. Where it disagrees with the gap analysis, the gap
analysis was checked against running code and wins.

## Repository map

| Path | Purpose | Read before changing it |
|---|---|---|
| `backend/app/api/` | FastAPI routes and dependencies | [backend/AGENTS.md](backend/AGENTS.md) |
| `backend/app/db/`, `backend/alembic/` | Sessions, tenancy context, migrations | [decision 0003](docs/decisions/0003-row-level-security.md) |
| `backend/app/core/pipeline/`, `core/ai/`, `core/knowledge/` | Answer pipeline, model router, retrieval | [target architecture](docs/architecture/target-architecture.md) |
| `backend/app/tasks/` | Celery jobs | [decision 0002](docs/decisions/0002-message-broker.md), [0006](docs/decisions/0006-idempotency.md) |
| `backend/app/core/billing/` | Plans, limits, Razorpay | [billing](docs/integrations/billing-razorpay.md) |
| `frontend/` | Next.js static export (dashboard) | [frontend/AGENTS.md](frontend/AGENTS.md) |
| `widget/` | Embeddable chat widget | [widget/AGENTS.md](widget/AGENTS.md) |
| `examples/website/` | A plain HTML site with the widget, used in the user manual | [USERMANUAL.md](USERMANUAL.md) |
| `sdk/` | JS and Python clients | [gap analysis, "Contracts"](docs/plan/gap-analysis.md#also-evaluated) |
| `services/reranker/` | Separate reranking service | [vector DB](docs/integrations/vector-db-qdrant.md) |
| `docker/`, `render.yaml`, `.github/workflows/` | Deployment and CI | [staging](docs/operations/staging-deployment.md), [recovery](docs/operations/disaster-recovery.md) |
| `load-tests/` | Locust suites | [load-tests/README.md](load-tests/README.md) |

## Commands

```bash
# Backend (Python 3.12)
cd backend
uv pip install -r requirements.txt -r requirements-dev.txt
python -m pytest tests -q -n auto                 # SQLite; no services needed
TEST_POSTGRES_URL=postgresql+psycopg2://postgres:postgres@localhost:5432/postgres \
  python -m pytest tests/postgres -q              # real PostgreSQL with pgvector

# Frontend and widget (Node 22)
cd frontend && npm ci && npm test && npm run typecheck && npm run build && npm run test:browser
cd widget   && npm ci && npm test && npm run lint && npm run build
```

`scripts/drill.sh` (Docker, ports 8080 and 8443) starts the staging Compose file, loses its data and
restores it, deploys a broken release and goes back. CI runs it when `docker/`, migrations or
its scripts change.

## Rules

1. Every tenant query runs in a session that carries an organization context.
   Never open `SessionLocal()` in a handler or task without setting one.
2. A tenant-supplied URL is fetched only through `app/core/net/`.
3. No unauthenticated endpoint that writes, except those listed in
   [backend/AGENTS.md](backend/AGENTS.md).
4. Schema changes go through Alembic, and must work while the previous release
   is still running (add, backfill, switch, then drop in a later release).
5. Write the failing test first where practical. A mocked model reply is not
   evidence about model behaviour.
6. Performance claims need a before and after run with the conditions recorded.
7. Never commit secrets, `.env` files or databases. Never print secret values.
8. No emoji in new code or docs. Plain wording; no invented numbers.
9. Do not call seeding or destructive endpoints on a live deployment.
10. `main` is linked publicly. Keep it deployable.

## Finishing a piece of work

Update `docs/plan/STATUS.md` in the same commit as the code: state, commit,
evidence, and what was not tested. If behaviour changed, update the existing
document that describes it rather than adding a new one.
