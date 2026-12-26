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

## Latest full run (phase 7 branch, same machine)

| Check | Result |
|---|---|
| Backend tests (SQLite, in-memory Redis and Qdrant) | 560 passed, and `test_secrets.py` added after that run passed on its own |
| Backend tests (PostgreSQL 16.2, pgvector 0.6.2, application role) | 42 passed; 2 skipped because they need a broker. The test for one customer's data was added after that run and passed on its own |
| Alert rules (promtool 2.53.0) | 20 rules valid; their tests pass |
| Shell scripts (shellcheck) | No findings |
| Compose files | Valid. Staging is started by the Drill workflow; the production file has never been started |
| Frontend (one unit test added since phase 6) | 17 unit and 75 browser tests passed, also in CI |
| Widget (2026-12-26, after the test on another site) | 13 passed; type check and build pass |
| Load, 40 users (phase 2; not repeated) | [Before and after](../operations/monitoring-observability.md#results-data-path-2026-12-26) |

Phase 1 also ran a real server by hand; see its rows below.

Not tested: the production Compose file, the published images, any real model or embedding call,
MySQL sources, the hosted API, the platform admin pages against a real API.

Before the next deployment: run a worker, or deleted things stay hidden and are never removed. A release
before phase 6 cannot check an Argon2id password, so going back locks out whoever signed in since. For the production Compose file read
[Production](../operations/staging-deployment.md#production): ports, required passwords and `DEPLOYMENT_ENV`
changed in phase 7. Also set `RABBITMQ_PASSWORD` (or keep Redis as broker), start
with `--remove-orphans`, let organizations create webhook secrets, sync every knowledge source again (chunk ids and the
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

## Phase 3: background work

| Id | Checkpoint | State | Acceptance | Commit | Evidence |
|---|---|---|---|---|---|
| 3.1 | One Celery app, named queues, daily jobs without beat | done | Every worker knows every task; analytics run daily | `5bb0191` | `test_jobs.py`; a real worker lists them. Before, daily analytics never ran |
| 3.2 | Jobs table: outbox, claims, retries, dead letters | done | Broker down, message lost or repeated, claim lost: each ends in one result | `5bb0191` | `test_jobs.py`; `tests/postgres/test_jobs.py` with 4 relays and 8 workers at once |
| 3.3 | Kill a worker mid-task | done | No loss, no duplicate, on RabbitMQ and Redis | `5bb0191` | `tests/postgres/test_worker.py`: 5 sources, worker killed during a download; each indexed once, each announced once. CI runs it on RabbitMQ 4.1 and Redis 7 and it passed on pull request 21 |
| 3.4 | Signed outgoing webhooks | done | Signature verifies; same id on retry; attempts visible | `5bb0191` | `test_jobs.py`. Creating a webhook through the API used to answer 500 |
| 3.5 | Syncs: one per source, two per organization, reason shown | done | A second request does not queue again | `5bb0191` | `test_jobs.py`. API change: 409 while a sync is running |
| 3.6 | Dashboard starts the sync | done | A source added in the dashboard is indexed | `5bb0191` | `sources.test.ts`. Before, it stayed "Pending" and offered no button. Not tried in a browser |
| 3.7 | Razorpay: signature, repeats, order, add-ons | done | The SDK accepts the same signature; an unknown result makes one add-on | `5bb0191` | `test_billing.py`, `test_usage_billing.py`. No call to Razorpay was made |
| 3.8 | `Idempotency-Key` | done | Five copies at once make one row | `5bb0191` | `test_jobs.py`, `tests/postgres/test_jobs.py`. The dashboard sends it since phase 6, the SDKs do not |
| 3.9 | RabbitMQ in the compose files, alerts | done | Files validate; stack runs | `5bb0191` | CI validates the files, and the worker test uses RabbitMQ. The compose stack itself was never started |

Export of data and deletion by `customer_id` moved to phase 7. `domain/event_bus.py`
is still unused; removing it needs the owner's yes.

## Phase 4: demo

Started before phase 3, which the plan allows.

| Id | Checkpoint | State | Acceptance | Commit | Evidence |
|---|---|---|---|---|---|
| 4.1 | Demo sign-in and read-only rules | done | A visitor's session is tried on every route; only listed ones answer | `cfa7fad` | `test_demo.py`; `tests/postgres/test_demo.py`. The published `demo@scout.io` login is turned off by migration 0014 where it still has the published password |
| 4.2 | Limits per visitor and address | done | 429 after the limit, also through the widget | `cfa7fad` | `test_demo.py`. Behind a host's proxies the address must be checked there |
| 4.3 | Daily ceiling on model spending | done | No provider call over the ceiling or without Redis | `cfa7fad` | `test_ai_budget.py`, streams through LiteLLM's canned provider. Prices come from LiteLLM's bundled list. No real provider was called |
| 4.4 | Start page, demo banner, messages | done | Waking, limit, budget and refusal are explained | `cfa7fad` | In a browser at phone size: started the demo with the API stopped and entered when it came back; limit, budget and read-only messages seen. Invented growth numbers removed from the dashboard. The button appears only with `DEMO_ENABLED` |
| 4.5 | Widget from one script tag | done | Works on a page of another origin | `cfa7fad` | `widget/tests/chat.test.tsx`; in a browser from an origin the API does not list. Before, the input was disabled until a session existed, and only sending created one |
| 4.8 | Widget on a site that is not ours | done | A customer's whole way works: account, chatbot, file, copied code, chat | this commit | By hand in a browser on 2026-12-26: [examples/website](../../examples/website/index.html) on its own origin with the script published on GitHub Pages, then with the new build, against a local API, worker and PostgreSQL. Test model, so the answers' content is not tested. Found and fixed: the site's CSS reached into the widget, `primaryColor` left the messages blue, no way to pass a `customerId`. Steps and pictures: [USERMANUAL.md](../../USERMANUAL.md) |
| 4.6 | Deployable `render.yaml` | done | Settings load as a closed, capped demo | `cfa7fad` | `test_render_blueprint.py`. The first deploy on Render (2026-12-26) stopped at start: `QDRANT_URL` was demanded although Qdrant is off. Fixed; the test now starts the settings with nothing else set, and the API was started by hand with exactly these settings |
| 4.7 | Hosted demo | in progress | Checklist in [decision 0004](../decisions/0004-demo-hosting.md) | | API live on Render since 2026-12-26 (`scout-demo-api.onrender.com`, free plan, Neon, Upstash, Gemini). Five questions answered correctly from the sample documents. `TRUSTED_PROXY_COUNT` measured: with 1 visitors shared limits, with 4 an invented address got past them, 3 is right. The public site is connected; the widget on the sample shop answers there. After a sleep the API took about 130 s to answer, longer than the 120 s the demo button waited: the image now holds compiled Python files (loading the app took 60 s without them and 9 s with them on a development machine) and the button waits 240 s. With that, one wake-up on Render took 110 s; the owner keeps the free plan. Of 14 different questions two got a wrong answer, both about returning a used tent; the sample document now states that rule plainly, and seven questions about returns were then answered correctly. The widget and the playground show bold text and lists instead of Markdown signs. The demo button and four dashboard pages were tried on the published site; the overview showed "undefined active now", fixed. Not tried from a second network |

## Phase 5: AI resilience

Merged as `337190d`, before phase 3.

| Id | Checkpoint | State | Acceptance | Commit | Evidence |
|---|---|---|---|---|---|
| 5.1 | Breaker, one attempt per model, total deadline | done | A dead model is skipped and comes back; all models together keep the deadline | `337190d` | `test_ai_outages.py`, over real HTTP. The client library had retried twice, so one dead model took three timeouts, and embeddings had none |
| 5.2 | Outages are errors, not answers | done | 503 with `Retry-After`; nothing cached or stored | `337190d` | `test_ai_outages.py`, `test_core_path.py`. API change: callers used to get status 200 with an apology |
| 5.3 | Embeddings, vector store or Redis down | done | Word matching; no answer without documents; chat without memory | `337190d` | `test_ai_outages.py`, `tests/postgres/test_flows.py` |
| 5.4 | Places per process and organization | done | Other requests stay fast; refusal before the message is counted | `337190d` | `test_ai_outages.py` and the drill. The share per organization is per process, not global |
| 5.5 | Budget per organization, cache for question vectors | done | One tenant cannot spend another's share | `337190d` | `test_ai_budget.py`, `test_ai_outages.py`. Off unless set |
| 5.6 | Provider outage drill | done | Report with conditions | `337190d` | [Results](../operations/monitoring-observability.md#results-provider-outage-2026-12-26) |
| 5.7 | Evaluation set and gate in CI | done | CI fails when search gets worse or a filter stops correct answers | `337190d` | `test_evaluation.py`: right document first for 24 of 30, found for all, with word-count vectors. The gate exposed filters that refused any answer with the word "prompt" and rewrote "Google Pay"; both fixed |
| 5.8 | Answers from real models | blocked | `scripts/evaluate.py --answers` | | Needs a provider key |
| 5.9 | Follow-up questions rewritten before the search | todo | Better on the evaluation set ([0009](../decisions/0009-agent-orchestration.md)) | | Needs 5.8 to judge |

## Phase 6: frontend

| Id | Checkpoint | State | Acceptance | Commit | Evidence |
|---|---|---|---|---|---|
| 6.1 | Undo for chatbots, sources and policies | done | Hidden at once, back within ten minutes, then removed with its vectors | `af80c69` | `test_undo.py`, `use.spec.ts`, and by script against a real worker. A deleted chatbot used to leave its vectors behind |
| 6.2 | Argon2id, sign-in sessions that can be ended | done | Logout ends the refresh token; a second use ends the session | `af80c69` | `test_user_sessions.py`. An access token still works for up to 30 minutes after logout |
| 6.3 | Shared shell, dialog, messages, fields, states, dark theme | done | No page without a waiting, failed and empty state | `5b00f0d` | `pages.spec.ts` for 10 dashboard and 6 admin pages; the developer pages use the same parts but have no failure test. A failed list used to look empty |
| 6.4 | Accessibility and layout | done | axe and keyboard checks pass in CI | `5b00f0d` | Before: faults on all 26 pages (118 elements), layout shift up to 0.134. After: none in either theme, at most 0.018 (Edge, 1280 by 900, replies after 300 ms). No screen reader and no Safari or Firefox was used |
| 6.5 | Sessions in the dashboard | done | An expired token is renewed once for all requests and tabs; a wrong password is an ordinary error | `5b00f0d` | `use.spec.ts`; several tabs at once were not tried. Before, everybody was signed out after 30 minutes, and by a wrong password in the two-factor form |
| 6.6 | Pages that did nothing | done | Policies, team, turning two-factor off and new recovery codes work | `5b00f0d` | `use.spec.ts`. Inviting is hidden, because the API has no invitation |
| 6.7 | Billing page cannot start a second subscription | done | With a subscription, or when it cannot be loaded, no checkout | `5b00f0d` | `use.spec.ts`. Since 2026-12-26 the API refuses it too, also for checkouts at the same moment: `test_billing.py`, `tests/postgres/test_jobs.py`. Never tried against Razorpay itself |
| 6.8 | Cookie sessions and CSRF | blocked | [Decision 0008](../decisions/0008-browser-sessions.md) | | Needs a domain |

Debounced search and optimistic updates stay "later" in the gap analysis.

## Phase 7: operations

| Id | Checkpoint | State | Acceptance | Commit | Evidence |
|---|---|---|---|---|---|
| 7.1 | Backup and restore | done | A drill brings back database, vectors and files | `2b4c64d` | By hand against PostgreSQL 16.2 and an S3 test server: data back after a later change; damaged, unfinished and partly hidden backups refused with the live data untouched. The Drill workflow lost and restored everything, Qdrant included, on 2026-12-26 at `a455db4` |
| 7.2 | Compose files that start | done | The drill starts staging | `2b4c64d` | Before, Vault's health check asked over HTTPS a server that speaks HTTP, and everything waited for Vault. Production published PostgreSQL, Redis and the monitoring to the network, and had no shared folder for uploads. The first drill found that staging workers had no `JWT_SECRET` and stopped at once, unnoticed; workers now have a health check |
| 7.3 | Deploy and go back | done | A release that does not start is replaced by the one before | `2b4c64d` | `scripts/deploy.sh`. In the drill of 2026-12-26 a broken release was replaced by the one before. A later run got a 502 seven seconds after a deploy: nginx waited 30 s after a failed look-up. It now waits 2 s (`resolver_timeout`) |
| 7.4 | Several copies of the API | done | Killing one of two loses at most the request it was answering | `2b4c64d` | nginx follows Docker's name server. In the drill of 2026-12-26, 1 of 100 requests failed and the slowest took 1.0 s |
| 7.5 | Logs joined by ids, without secrets | done | | `2b4c64d` | `test_telemetry.py`. Workers log JSON too; the Grafana link pointed at a label that did not exist |
| 7.6 | Error reports and traces | done | Neither contains what a customer wrote | `2b4c64d` | `test_telemetry.py` reads the events as they would be sent. Never sent to a real service |
| 7.7 | Objectives and alerts | done | Rules have tests | `2b4c64d` | `alerts_test.yml`. Alertmanager has never sent a message |
| 7.8 | Image scan and list of contents | done | CI stops at a critical flaw that has a fix | `2b4c64d` | The scan passed in CI on PR 23. The SBOM is made when images are published from `main` |
| 7.9 | Export and deletion for one customer | done | Only that customer, only that organization | `2b4c64d` | `test_customers.py`, `tests/postgres/test_flows.py`. No page in the dashboard |

## Waiting for the owner

| Decision | Options | Needed for |
|---|---|---|
| Hosting and monthly budget | [Decision 0004](../decisions/0004-demo-hosting.md) | 4 |
| Domain | Any; dashboard and API must share it | 6 |
| Model provider key and daily cap | Gemini free tier first | 4 |
| How long to keep messages and events per plan | For example 30 days on free, 12 months on paid; deleting is permanent | 2 |
| When to bill overage | On the first day over the allowance (today; the rest of the month is not billed), or once after the month ends | 3 |
| Error tracker | Sentry free plan, or self-hosted GlitchTip | 7 |
| What a `member` may do | Today: everything an organization admin can | 2 |
| Disable the published demo account on any deployment that was seeded | Migration 0014 does it when this release is deployed; until then only the owner can | now |
