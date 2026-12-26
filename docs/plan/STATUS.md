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

## Latest full run (`bbabb07`, same machine)

| Check | Result |
|---|---|
| Backend tests (SQLite, in-memory Redis and Qdrant) | 386 passed in 39 s with 7 workers |
| Backend tests (PostgreSQL 16.2, pgvector 0.6.2, application role) | 22 passed |
| Frontend | 9 passed; type check and build pass |
| Widget | 5 passed; lint and build pass |
| `pip-audit` | No known vulnerabilities |
| Real server, by hand | `migrate.py`, `seed_demo.py`, uvicorn as the application role: sign-in, widget answer with the mock model, messages and usage saved, 429 after ten wrong passwords, Redis absent |

Not tested: image builds and running the compose files (no Docker daemon), the CI
workflow on GitHub, any real model or embedding call, MySQL sources, the hosted
site, load, backup and restore.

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
| 1.3 | CI on `main`, PostgreSQL service, audits, secret scan | doing | Workflow runs on push and pull request | `49ca725` | Workflow written: push to `main` and pull requests, PostgreSQL job, image build, `pip-audit` and `npm audit` (both clean locally), gitleaks. It has not run on GitHub; the PostgreSQL job needs checkpoint 1.7 |
| 1.4 | API keys: hash lookup, expiry, `X-API-Key` | done | Expired key 401; valid key works on tenant routes, not on key or MFA routes | `105ceca` | `tests/test_api_keys.py` (22 cases) and one flow on PostgreSQL. Existing keys keep working and are upgraded on first use. Python and JavaScript SDK format (bearer) accepted |
| 1.5 | Outbound request guard | done | Private, metadata, redirect and rebinding cases refused | `bbabb07` | `tests/test_outbound.py`: internal, metadata and embedded IPv6 addresses, redirects, a second DNS answer, SQL and Git addresses, repository links. On PostgreSQL: writes in a query refused (`tests/postgres/test_sql_source.py`). By hand: TLS fetch and pinned Git clone from public hosts. MySQL not tested against a server. A network rule for the worker is still advised |
| 1.6 | Limits on login, MFA and widget sessions | done | 429 after the limit; counters shared through Redis | `105ceca` | `tests/test_rate_limit.py`: login per address, per account and address, and per account; second factor per user; widget sessions and messages; fallback when Redis is down. Replaces slowapi. The number of proxies in front of a hosted deployment must be checked there |
| 1.7 | Forced row-level security | done | On PostgreSQL as a non-owner role: no context gives no rows; context survives commit; cross-tenant write refused | `08556af` | `tests/postgres` runs the real migration step and connects as a role that owns nothing: 17 passed on PostgreSQL 16.2 with pgvector 0.6.2. Covers no context, commit, pooled connections, cross-tenant read and write, schema changes refused, one migration down and up, login to widget answer, offboarding. Compose uses the two roles; not run in Docker. Existing deployments need `MIGRATION_DATABASE_URL` |
| 1.8 | Core answer path | done | Question reaches the model; two tenants' chunks coexist; pgvector search returns results | `08556af` | `tests/test_core_path.py` (in-memory Qdrant) and `tests/postgres/test_flows.py` (pgvector). Also: chatbot tier selects the model, caches keyed by chatbot and policies, outages not cached, streamed replies and usage saved. Model replies are canned; no real provider was called |
| 1.9 | Broken endpoints: upload, organization update, readiness, Vault values, connector errors | done | One regression test each | `bbabb07` | Upload, ownership and parsing of PDF, DOCX and text (`test_outbound.py`); connector errors now mark the source failed; readiness (`test_health.py`); Vault values (`test_settings_sources.py`); organization update (`test_core_path.py`). The dashboard does not show the reason of a failure yet |
| 1.10 | Hosted dashboard calls the API by absolute URL; widget message contract | doing | Tests on both; needs a live check after deployment | `08556af` | Dashboard: `frontend/tests/api-urls.test.ts`. Widget: `test_core_path.py` sends the widget's exact body. A live check after deployment remains |
| 1.11 | Compose and image builds | doing | `docker compose build` passes | `49ca725` | Build contexts corrected, one root `.dockerignore` keeps `.env` out of images. `docker compose config` passes for quick-start and staging. No image was built (no Docker daemon) |

Phases 2 to 7 are described in [README.md](README.md#phases); their checkpoints
are added here when the phase starts.

## Waiting for the owner

| Decision | Options | Needed for |
|---|---|---|
| Hosting and monthly budget | [Decision 0004](../decisions/0004-demo-hosting.md) | 4 |
| Domain | Any; dashboard and API must share it | 6 |
| Model provider key and daily cap | Gemini free tier first | 4 |
| Pushing this branch and opening a pull request | CI runs only there. Merging deploys: `render.yaml` has `autoDeploy: true` | 1.3, 1.10, 1.11 |
| Error tracker | Sentry free plan, or self-hosted GlitchTip | 7 |
| What a `member` may do | Today: everything an organization admin can | 2 |
| Disable the published demo account on any deployment that was seeded | Only the owner has access | now |
