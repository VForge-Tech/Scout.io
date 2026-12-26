# Production plan

Baseline: commit `a073fc9` on `main`. Written 2026-12-26.
Status lives in [STATUS.md](STATUS.md); item-by-item comparison in
[gap-analysis.md](gap-analysis.md); parallel work split in
[agent-lanes.md](agent-lanes.md); target design in
[target-architecture.md](../architecture/target-architecture.md).

## Where the project starts

The structure is sound: clear modules, tenant filters in every query that was
read, a documented API, an observability stack, a reranker already split out.
Running it, rather than reading the feature list, shows that the main path does
not work end to end. Measured on the baseline:

| Finding | Evidence |
|---|---|
| The model never receives the current question | `response_pipeline.py` builds the prompt before adding the user message |
| The embedded widget cannot send a message | API requires `session_id` in the body, widget does not send it: 422 |
| Qdrant sources overwrite each other, across tenants | point ids are `0..n` for every source; organization A went from 3 chunks to 0 after B was indexed |
| pgvector search always fails | `:query_vec::vector` is not parsed as a bind parameter: SQL syntax error |
| Qdrant search falls back silently | `QdrantClient.search` no longer exists in the installed 1.21; the fallback scans 100 points |
| File upload returns 500, and nothing ingests uploads | `Path / UUID` raises `TypeError` |
| A fresh install cannot connect to PostgreSQL | unpinned SQLAlchemy 2.1 defaults to `psycopg`; only `psycopg2` is installed |
| The hosted login page cannot reach the API | relative `fetch('/api/v1/...')` on a static GitHub Pages site |
| API keys authenticate nothing | `authenticate_api_key` is not used by any route: `X-API-Key` gives 401 |
| Anyone can create a demo admin with a published password | `POST /api/v1/admin/seed-public` |

So the first phase is wider than security: it also makes the core path work and
gives it tests that would have caught this.

## Product requirements as understood

**Users.** Organization admins and members (dashboard); end customers (widget,
anonymous); developers (API keys, SDKs, webhooks); platform admins (all
organizations, second factor mandatory).

**Core flows.**
1. Register, which creates an organization and its first admin.
2. Create a chatbot, add knowledge sources, sync them, see their status.
3. Set policies (`source_filter`, `content_filter`) per chatbot or organization.
4. Test in the playground, then embed the widget.
5. A customer opens the widget, asks, and gets a streamed answer grounded in
   that chatbot's sources, or a clear statement that the sources do not cover it.
6. Review analytics and usage; upgrade through Razorpay.
7. Offboard an organization: all rows, vectors, caches and files are removed,
   and proof is kept.

**Tenancy rules.** Every tenant row belongs to one organization. No read, write,
cache hit or vector match crosses organizations. Platform admin access is
explicit and audited. Answers for one chatbot must not come from another
chatbot's sources or cache.

**Limits** (`core/billing/plans.py`): chatbots, sources, messages per month and
included tokens by plan (Free, Starter, Growth, Scale), enforced only when
`BILLING_ENABLED=true`. Request body 10 MB.

## Goals and non-goals

Goals: tenant isolation that holds when application code has a bug; no lost or
duplicated work; predictable cost; a demo that is safe to share; a repository a
newcomer can operate.

Not goals now: Kubernetes, multi-region, Kafka, splitting the API into services.
[Decision 0001](../decisions/0001-modular-monolith.md) says what would change that.

## Target load (assumptions, not measurements)

No real traffic exists. These numbers size the design and must be replaced once
there is traffic.

| | Demo | Launch | Growth |
|---|---|---|---|
| Organizations | 1 | 100 | 1,000 |
| Concurrent chats | 5 | 50 | 500 |
| Messages per day | 200 | 20,000 | 200,000 |
| Chunks stored | 1,000 | 1 million | 10 million |

## Service objectives (proposed)

| Objective | Target | Window |
|---|---|---|
| API availability (non-5xx, excluding `/health`) | 99.5% | 30 days |
| Read endpoints, server p95 | 300 ms | 7 days |
| Chat, server time before the model call, p95 | 500 ms | 7 days |
| Chat, time to first token, p95 | 3 s | 7 days |
| Ingestion of a source under 1 MB, p95 | 2 min | 7 days |
| Recovery point / recovery time | 24 h / 4 h | drill each quarter |

Known starting point: the report in
[monitoring-observability.md](../operations/monitoring-observability.md) shows a
client p95 of 31 s at about 72 users on one process with a mocked model, against
roughly 200 ms inside the pipeline. That is thread-pool queueing.

## Phases

| Phase | Outcome | Exit test |
|---|---|---|
| 0 Plan | These documents | Every checklist item judged with evidence |
| 1 Safety, test base, working core path | Isolation enforced by PostgreSQL; the main flow works | PostgreSQL suite in CI; ask a question, get the right source |
| 2 Data path | Indexes, pagination, pools, short sessions, counters | Locust before and after, conditions recorded |
| 3 Async | One Celery app on RabbitMQ, retries, dead letters, outbox, webhook delivery | Kill a worker mid-task: no loss, no duplicate |
| 4 Demo | Public link that is safe to share | Checklist in [decision 0004](../decisions/0004-demo-hosting.md) |
| 5 AI resilience | Circuit breaker, budgets, evaluation | Provider outage drill; evaluation gate in CI |
| 6 Frontend | Revocable sessions (cookies once there is a domain), accessible and complete states | axe and keyboard checks pass |
| 7 Operations | Traces, errors, alerts, staging, rollback, restore drill | Drill reports with dates |

Phase 4 can move ahead of 2 and 3. The demo uses pre-indexed, read-only
documents, so it needs no worker or broker. It does need phase 1, and it needs
the frontend to call the API by absolute URL.

## Risks

| Risk | Effect | Handling |
|---|---|---|
| Forcing row-level security breaks an untested path | 500s or empty results | PostgreSQL tests per flow; bypass is one explicit call; migration has a downgrade |
| Existing deployment connects as owner or superuser | Policies silently do nothing | Startup check; refuses to start in production |
| Demo abuse or model cost | Money, reputation | Hard daily cap that fails closed |
| Providers retire models | Chat stops | Names in configuration; startup warning for known-retired names |
| Demo password is in Git history | Account takeover where it was seeded | Owner must check and disable the account on any deployment |
| Changing the embedding model | Mixed vectors, wrong results | Store model and dimension per collection; re-index to switch |
