# Status

Update this in the same commit as the work. States: `todo`, `doing`, `done`,
`blocked`. "Done" needs evidence someone else can repeat.

Last updated: 2026-12-26.

## Baseline (`a073fc9`, Windows 11, Python 3.12)

| Check | Result |
|---|---|
| Backend tests (SQLite) | 223 passed, 8 skipped, 10 errors in 243 s. The errors are fixtures in `test_offboarding.py` patching a removed name |
| Frontend | 6 passed; type check and build pass |
| Widget | 5 passed; type check and build pass |
| Migrations | 0001 to 0010 apply on PostgreSQL 16.2 |
| Hosted dashboard | Page loads; login cannot reach the API; the API host gave no response in 110 s |

Not tested at the baseline: Docker images and compose files, real model calls,
load, backup and restore.

## Latest full run (phase 5 branch, same machine)

| Check | Result |
|---|---|
| Backend tests (SQLite, in-memory Redis and Qdrant) | 484 passed in 49 s with 7 workers |
| Backend tests (PostgreSQL 16.2, pgvector 0.6.2, application role) | 37 passed |
| Frontend (unchanged since phase 4) | 15 passed; type check and build pass |
| Widget (unchanged since phase 4) | 10 passed; type check and build pass |
| Load, 40 users (phase 2; not repeated) | [Before and after](../operations/monitoring-observability.md#results-data-path-2026-12-26) |
| Built dashboard in a browser, against the seeded database | Sign-in, knowledge sources and analytics load; no console errors |

Phase 1 also ran a real server by hand; see its rows below.

Not tested: running the compose files or the published images, any real
model or embedding call, MySQL sources, the hosted API, backup and restore, the
changed platform admin pages in a browser.

Before the next deployment: sync every knowledge source again (chunk ids and the
embedding model changed), and read "Two database roles" in the
[system architecture](../architecture/system-architecture.md).

## Phase 0

| Id | Checkpoint | State | Acceptance | Commit | Evidence |
|---|---|---|---|---|---|
| 0.1 | Plan documents | done | Every checklist item judged with evidence | `e5c6a31` | [gap analysis](gap-analysis.md) |

## Phase 1: safety, test base, working core path

| Id | Checkpoint | State | Acceptance | Commit | Evidence |
|---|---|---|---|---|---|
| 1.1 | Test base and locked dependencies | done | Suite passes in parallel from a clean install; `.env` in a parent folder is ignored | `623f4e0` | 237 passed, 8 skipped, 0 errors in 61 s with `-n 8` (was 243 s and 10 errors). Python environment 1.7 GB to 224 MB on Windows. Image build not tested |
| 1.2 | Remove `seed-public`, generate the demo password | done | Route gives 404; no published password; a test lists every unauthenticated route | `1c57009` | `tests/test_route_auth.py` requests every operation without credentials (it failed only on `seed-public` before the change); `tests/test_seed_demo.py`. Install scripts: syntax checked, not run (needs Docker) |
| 1.3 | CI on `main`, PostgreSQL service, audits, secret scan | done | Workflow runs on push and pull request | this commit | Runs on pull requests: https://github.com/VForge-Tech/Scout.io/pull/1. Backend on SQLite and PostgreSQL, frontend, widget, backend image, audits and secret scan. Passed on `main` after merging (`c1333b7`) |
| 1.4 | API keys: hash lookup, expiry, `X-API-Key` | done | Expired key 401; valid key works on tenant routes, not on key or MFA routes | `105ceca` | `tests/test_api_keys.py` (22 cases) and one flow on PostgreSQL. Existing keys keep working and are upgraded on first use. Python and JavaScript SDK format (bearer) accepted |
| 1.5 | Outbound request guard | done | Private, metadata, redirect and rebinding cases refused | `bbabb07` | `tests/test_outbound.py`: internal, metadata and embedded IPv6 addresses, redirects, a second DNS answer, SQL and Git addresses, repository links. On PostgreSQL: writes in a query refused (`tests/postgres/test_sql_source.py`). By hand: TLS fetch and pinned Git clone from public hosts. MySQL not tested against a server. A network rule for the worker is still advised |
| 1.6 | Limits on login, MFA and widget sessions | done | 429 after the limit; counters shared through Redis | `105ceca` | `tests/test_rate_limit.py`: login per address, per account and address, and per account; second factor per user; widget sessions and messages; fallback when Redis is down. Replaces slowapi. The number of proxies in front of a hosted deployment must be checked there |
| 1.7 | Forced row-level security | done | On PostgreSQL as a non-owner role: no context gives no rows; context survives commit; cross-tenant write refused | `08556af` | `tests/postgres` runs the real migration step and connects as a role that owns nothing: 17 passed on PostgreSQL 16.2 with pgvector 0.6.2. Covers no context, commit, pooled connections, cross-tenant read and write, schema changes refused, one migration down and up, login to widget answer, offboarding. Compose uses the two roles; not run in Docker. Existing deployments need `MIGRATION_DATABASE_URL` |
| 1.8 | Core answer path | done | Question reaches the model; two tenants' chunks coexist; pgvector search returns results | `08556af` | `tests/test_core_path.py` (in-memory Qdrant) and `tests/postgres/test_flows.py` (pgvector). Also: chatbot tier selects the model, caches keyed by chatbot and policies, outages not cached, streamed replies and usage saved. Model replies are canned; no real provider was called |
| 1.9 | Broken endpoints: upload, organization update, readiness, Vault values, connector errors | done | One regression test each | `bbabb07` | Upload, ownership and parsing of PDF, DOCX and text (`test_outbound.py`); connector errors now mark the source failed; readiness (`test_health.py`); Vault values (`test_settings_sources.py`); organization update (`test_core_path.py`). The dashboard does not show the reason of a failure yet |
| 1.10 | Hosted dashboard calls the API by absolute URL; widget message contract | doing | Tests on both; needs a live check after deployment | `08556af` | Dashboard: `frontend/tests/api-urls.test.ts`. Widget: `test_core_path.py` sends the widget's exact body. A live check after deployment remains |
| 1.11 | Compose and image builds | doing | `docker compose build` passes | this commit | The backend image builds and starts on GitHub; compose files validate. After merging, the Build Images workflow built and published all three images. No stack started |

## Phase 2: data path

| Id | Checkpoint | State | Acceptance | Commit | Evidence |
|---|---|---|---|---|---|
| 2.1 | Load test with a baseline | done | Before and after with conditions recorded | `fbda342` | `load-tests/data_path_locustfile.py`; results linked above |
| 2.2 | Indexes | done | Every foreign key indexed; models match the migrated database | `fbda342` | Migration 0013, `test_data_path.py`. With all of `migrate.py` it took 12 s on 1,000,000 messages and 500,000 usage rows (`fsync=off`); writes to a table wait while its index builds |
| 2.3 | Connections: none held during model calls, explicit pool, statement timeout | done | Pool empty while the model answers, on all four chat routes | `fbda342` | `test_data_path.py`; the four cases fail with the fix turned off |
| 2.4 | Pagination | done | Pages visit every row once, equal timestamps included; at most 200 rows | `fbda342` | `test_data_path.py`, `api-urls.test.ts`. Daily analytics stay unpaged, limited by their date range |
| 2.5 | N+1 queries | done | Session list uses 3 statements | `fbda342` | Session list, onboarding funnel, `/knowledge-sources` and `/analytics/sources` for the dashboard |
| 2.6 | Monthly message counter | done | Eight requests at once cannot pass a quota of five | `fbda342` | `test_data_path.py`. Messages stored by the previous release while both run are not counted after a month's first count |
| 2.7 | Suspending an organization | done | Dashboard, API key and widget get 403; can be lifted | `fbda342` | `test_suspension.py`. Background jobs already queued still run |
| 2.8 | SDKs call routes that exist | done | Both run against the real app | `fbda342` | `test_sdks.py`. `base_url` is now required: the old default was a host this project has not set up |
| 2.9 | Roles within an organization | blocked | Permission table tested per role | | Needs the owner's decision below |
| 2.10 | Retention of messages and events | blocked | Batched deletes by plan | | Needs the owner's decision below |

## Phase 4: demo

Started before phase 3, which the plan allows.

| Id | Checkpoint | State | Acceptance | Commit | Evidence |
|---|---|---|---|---|---|
| 4.1 | Demo sign-in and read-only rules | done | A visitor's session is tried on every route; only listed ones answer | `cfa7fad` | `test_demo.py`; `tests/postgres/test_demo.py`. The published `demo@scout.io` login is turned off by migration 0014 where it still has the published password |
| 4.2 | Limits per visitor and address | done | 429 after the limit, also through the widget | `cfa7fad` | `test_demo.py`. Behind a host's proxies the address must be checked there |
| 4.3 | Daily ceiling on model spending | done | No provider call over the ceiling or without Redis | `cfa7fad` | `test_ai_budget.py`, streams through LiteLLM's canned provider. Prices come from LiteLLM's bundled list. No real provider was called |
| 4.4 | Start page, demo banner, messages | done | Waking, limit, budget and refusal are explained | `cfa7fad` | In a browser at phone size: started the demo with the API stopped and entered when it came back; limit, budget and read-only messages seen. Invented growth numbers removed from the dashboard. The button appears only with `DEMO_ENABLED` |
| 4.5 | Widget from one script tag | done | Works on a page of another origin | `cfa7fad` | `widget/tests/chat.test.tsx`; in a browser from an origin the API does not list. Before, the input was disabled until a session existed, and only sending created one |
| 4.6 | Deployable `render.yaml` | done | Settings load as a closed, capped demo | `cfa7fad` | `test_render_blueprint.py`. Not deployed |
| 4.7 | Hosted demo | blocked | Checklist in [decision 0004](../decisions/0004-demo-hosting.md) | | Needs the owner's accounts and choice of plan |

## Phase 5: AI resilience

Started before phase 3. Capping ingestion per organization stays in phase 3.

| Id | Checkpoint | State | Acceptance | Commit | Evidence |
|---|---|---|---|---|---|
| 5.1 | Breaker, one attempt per model, total deadline | done | A dead model is skipped and comes back; all models together keep the deadline | this branch | `test_ai_outages.py`, over real HTTP. The client library had retried twice, so one dead model took three timeouts, and embeddings had none |
| 5.2 | Outages are errors, not answers | done | 503 with `Retry-After`; nothing cached or stored | this branch | `test_ai_outages.py`, `test_core_path.py`. API change: callers used to get status 200 with an apology |
| 5.3 | Embeddings, vector store or Redis down | done | Word matching; no answer without documents; chat without memory | this branch | `test_ai_outages.py`, `tests/postgres/test_flows.py` |
| 5.4 | Places per process and organization | done | Other requests stay fast; refusal before the message is counted | this branch | `test_ai_outages.py` and the drill. The share per organization is per process, not global |
| 5.5 | Budget per organization, cache for question vectors | done | One tenant cannot spend another's share | this branch | `test_ai_budget.py`, `test_ai_outages.py`. Off unless set |
| 5.6 | Provider outage drill | done | Report with conditions | this branch | [Results](../operations/monitoring-observability.md#results-provider-outage-2026-12-26) |
| 5.7 | Evaluation set and gate in CI | done | CI fails when search gets worse or a filter stops correct answers | this branch | `test_evaluation.py`: right document first for 24 of 30, found for all, with word-count vectors. The gate exposed filters that refused any answer with the word "prompt" and rewrote "Google Pay"; both fixed |
| 5.8 | Answers from real models | blocked | `scripts/evaluate.py --answers` | | Needs a provider key |
| 5.9 | Follow-up questions rewritten before the search | todo | Better on the evaluation set ([0009](../decisions/0009-agent-orchestration.md)) | | Needs 5.8 to judge |

Phases 3, 6 and 7 are described in [README.md](README.md#phases); their checkpoints
are added here when the phase starts.

## Waiting for the owner

| Decision | Options | Needed for |
|---|---|---|
| Hosting and monthly budget | [Decision 0004](../decisions/0004-demo-hosting.md) | 4 |
| Domain | Any; dashboard and API must share it | 6 |
| Model provider key and daily cap | Gemini free tier first | 4 |
| How long to keep messages and events per plan | For example 30 days on free, 12 months on paid; deleting is permanent | 2 |
| Error tracker | Sentry free plan, or self-hosted GlitchTip | 7 |
| What a `member` may do | Today: everything an organization admin can | 2 |
| Disable the published demo account on any deployment that was seeded | Migration 0014 does it when this release is deployed; until then only the owner can | now |
