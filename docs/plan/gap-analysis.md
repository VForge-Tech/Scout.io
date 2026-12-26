# Gap analysis

Compared against commit `a073fc9`. "Run" means the behaviour was observed by
executing the code on 2026-12-26 (Python 3.12, PostgreSQL 16.2 with pgvector
0.6.2, in-memory Qdrant client). "Read" means it was taken from the source only.
Paths are relative to `backend/app/` unless they start with another top folder.

Verdicts: **have** (keep), **improve** (exists, not good enough), **add**
(missing, wanted), **later** (right idea, no need yet), **not suitable**.
Phases are defined in [README.md](README.md). Current state of the fixes is in
[STATUS.md](STATUS.md); this file describes the baseline.

## Defects found on the main path

These are not on any checklist and matter more than most items that are.

| Item | Current state and evidence | Verdict | Reason | Phase |
|---|---|---|---|---|
| Question missing from the prompt | `core/pipeline/response_pipeline.py` `_prepare_context` calls `build_context` before `add_message`. Run: the first model call does not contain the question | improve | Chat cannot answer | 1 |
| Widget message contract | `schemas/widget.py` requires `session_id`; `widget/src/components/ChatWidget.tsx` sends only `content` and `metadata`. Read | improve | Every widget message is a 422 | 1 |
| Qdrant point ids | `core/knowledge/qdrant_store.py` uses `metadata.get("chunk_id", i)` and nothing sets `chunk_id`. Run: indexing B removed all of A's chunks | improve | Loses data across tenants | 1 |
| pgvector search | `core/knowledge/pgvector_store.py` `:query_vec::vector`. Run: SQL syntax error on every search | improve | `render.yaml` and quick-start use this store | 1 |
| Qdrant search API | Calls `client.search`, absent in 1.21 (run). The `except` hides it and scans the first 100 points of all tenants | improve | Silent loss of retrieval quality | 1 |
| Ungrounded retry | When an answer fails the overlap check, `run()` asks again without the context, then returns it | improve | Contradicts "answer only from the context" | 1 |
| Chatbot tier ignored | `ResponsePipeline` accepts `behaviour` and never uses it; always "balanced". Read | improve | Users choose a tier that does nothing | 1 |
| Deleted sources keep answering | `api/endpoints/knowledge_sources.py` delete removes the row, not the vectors. Read | improve | Privacy and correctness | 1 |
| Offboarding skips pgvector | `domain/offboarding/service.py`: the store is `None` unless injected. Run | improve | Deletion report would be wrong | 1 |
| Uploads | `api/endpoints/uploads.py` `Path / UUID`: `TypeError`, 500 (run). `chatbot_id` is an unchecked string. No parser reads the file afterwards | improve | README lists PDF, Markdown, DOCX and TXT upload as a feature | 1 (error, ownership), 3 (parsing) |
| Streamed usage not saved | `run_stream` adds an `LLMUsage` row and nothing commits. Run: 0 rows after a streamed reply, 1 after a normal one. The assistant message is not stored either | improve | The widget streams by default, so usage billing sees almost nothing | 2 |
| Organization update | `PUT /organizations/me` refreshes an object from another session: `InvalidRequestError` (run) | improve | Settings page always fails | 1 |
| Response cache key | `core/memory/optimization_memory.py` keys on query and organization only | improve | One chatbot can serve another's answer, past its policies | 1 |
| Vault values | `SecretManager.get_secret` returns the whole KV dictionary, not `value` (run). `DEPLOYMENT_ENV=production` cannot start | improve | The documented production mode has never worked | 1 |
| `.env` lookup | `core/secrets.py` `load_dotenv(override=True)` searches parent folders and overrides real variables. Run: an explicit `DATABASE_URL` was replaced by one from a parent folder | improve | Tests or migrations can hit the wrong database | 1 |
| Unpinned dependencies | A fresh install gives SQLAlchemy 2.1, which needs `psycopg`. Run: `ModuleNotFoundError` on connect | improve | The next image build would not start | 1 |
| Compose builds | `docker/*.yml` use context `../backend`, but the Dockerfile copies `backend/requirements.txt`, which needs the repository root. Read | improve | Quick-start, staging and production compose cannot build | 1 |
| Hosted dashboard | Login, signup and four more pages use relative `fetch('/api/...')`; GitHub Pages returns 404 (run) | improve | Nobody can sign in on the hosted site | 1 |
| Embeddable bundle | Rollup leaves React external, so the snippet needs React globals on the host page; the snippet's `apiUrl` is the application name and its CDN host is a placeholder. Read | improve | The copy-paste embed cannot run on a normal site | 4 |
| Request metrics | `core/metrics.py` resolves the route before routing. Run: every request is labelled `/api/v1` | improve | No per-endpoint latency, so no p95. **Done in phase 2** | 7 |
| Nightly backup | `docker/backup/entrypoint.sh` writes a user field (`root`) into a BusyBox crontab, which has none; start-up backup defaults to off in `docker-compose.prod.yml`. Read | improve | Backups probably never run. **Done: schedule, uploads, metric and alert** | 7 |

## Fast

| Item | Current state and evidence | Verdict | Reason | Phase |
|---|---|---|---|---|
| CDN | GitHub Pages serves the dashboard through its own CDN (run: `X-Cache` header, 10 min cache). The widget script has no real CDN | improve | Publish the widget there under a versioned path. A paid CDN adds nothing yet | 4 |
| Database indexes | Run: 19 foreign keys have no index, including `messages.session_id`, `sessions.organization_id`, `users.organization_id` | add | Row-level security adds `organization_id` to every query, so these come first | 2 |
| Code splitting by page | Next.js Pages Router splits per page; `recharts` is imported only by the analytics page | have | Load charts dynamically if that page is slow | - |
| Connection pooling | `db/session.py` default pool (5 plus 10), no recycle or timeout. `pgvector_store.py` opens a second pool | improve | One pool, explicit sizes, and `statement_timeout`. PgBouncer once instances times pool size nears `max_connections` | 2 |
| Redis caching | Answer, chunk and session caches exist. The key omits the chatbot, and nothing is invalidated on re-sync | improve | Wrong keys are worse than no cache | 1 (keys), 5 |
| Debounced search | Only `admin/organizations` has a search box and it filters in memory | later | Needed when server-side search exists | 6 |
| Lazy-loaded images | One `<img>` in the frontend: the two-factor QR code | not suitable | There are no images to defer | - |
| WebP | No raster images are shipped | not suitable | Use WebP or SVG if marketing images are added | - |
| API pagination | `.all()` without a limit in chatbots, policies, sources, API keys, webhooks, admin organizations and the onboarding funnel. Admin logs take an unbounded `limit` | add | Cursor pagination (`created_at`, `id`) with a maximum page | 2 |
| N+1 fixes | `sessions.py` counts messages per session (51 queries). The onboarding funnel runs 4 per organization. The dashboard fetches sources per chatbot | improve | Group in SQL | 2 |
| Brotli | GitHub Pages sent gzip (run). nginx and FastAPI do not compress | improve | Turn on compression in nginx for JSON, never for event streams. Brotli only if a CDN offers it. **Gzip for JSON and scripts in nginx, streams left alone** | 7 |

## Looks good

| Item | Current state and evidence | Verdict | Reason | Phase |
|---|---|---|---|---|
| Dark mode | Dashboard: none. Widget: has a theme | add | Colour variables already exist in `globals.css`. **Done: follows the system, or chosen per browser** | 6 |
| Toasts | None; results appear inline or not at all | add | One small provider, announced to screen readers. **Done, read out by screen readers** | 6 |
| Clear form errors | `extractApiError` joins validation messages into one line; `.input-error` exists but pages do not map fields | improve | Show the message next to the field. **Done: at the field, which gets the focus** | 6 |
| Undo | None; two native `confirm()` calls and a modal | add | For removing sources, policies and chatbots: soft delete with a short window. Not for offboarding. **Done for sources, policies and chatbots, ten minutes** | 6 |
| Skeleton loaders | Text such as "Loading..." | add | Lists and dashboard cards. **Done on every page that loads something** | 6 |
| Optimistic UI | None | later | Worth it for renames and toggles. Never for billing or deletion | 6 |
| No layout shift | Not measured | improve | Measure first; reserve space with skeletons. **Done: highest score 0.134 before, 0.018 after** | 6 |
| Responsive layouts | 37 breakpoint classes over 26 pages; the sidebar does not collapse | improve | Recruiters may open the demo on a phone. **Done: no page scrolls sideways at 360 px** | 4 (demo pages), 6 |
| Empty states | Present on several lists. The Team and Policies pages say "coming soon", and Invite does nothing | improve | Add the next action; remove dead buttons. **Done. Policies works, Team lists the members, the invite button is gone** | 6 |
| Page transitions | Fade-in on some cards | not suitable | Low value and works against reduced-motion. Keep what exists and honour `prefers-reduced-motion` | - |

## Secure

| Item | Current state and evidence | Verdict | Reason | Phase |
|---|---|---|---|---|
| Public seeding | `admin.py` `POST /admin/seed-public`, no authentication; the password is in `scripts/seed_demo.py` and on the login page | improve | Remove; generate the password | 1 |
| Two-factor login | TOTP and recovery codes in `mfa.py`. No attempt limit on `verify-login`; a code can be reused within its window; the secret is encrypted with a key derived from `JWT_SECRET` | improve | Limits now; replay check and separate key later | 1, 6 |
| Row-level security | Migration 0006 enables it; run: not forced on any table. `usage_billing_records`, `organizations` and `knowledge_vectors` have none. Compose connects as a superuser. Context is lost at the first commit. `get_db` exposes `org_id` as a query parameter on 73 operations (run) | improve | [Decision 0003](../decisions/0003-row-level-security.md) | 1 |
| Webhook signatures | Razorpay: HMAC over the raw body, constant-time, but compared as base64 while Razorpay sends hex, so every real event would have been refused. Outgoing: no secret is ever generated and there is no delivery code, although the docs describe it | improve, add | Sign with a timestamp when delivery is built | 3, done |
| Dependency updates | None. Run: `npm audit` reports 1 critical and 3 high in frontend runtime packages, including `next` | add | Dependabot, audit in CI, locked Python versions | 1 |
| Argon2id with rehash on login | bcrypt, cost 12 | add | Also removes bcrypt's 72-byte limit; rehash after a successful login. **Done** | 6 |
| Server-side API keys | Provider keys stay on the server. Tenant keys are created and hashed but no route accepts them (run: 401). The lookup would run bcrypt on every active key and ignores `expires_at` | improve | [Decision 0005](../decisions/0005-api-key-hashing.md) | 1 |
| RBAC | Only `platform_admin` is enforced. Run: a `member` can delete a chatbot; billing is open to members too (read). No way to invite a user. Suspending an organization stores a flag nothing reads | improve | Permission table by role; needs a product decision on what members may do | 2 |
| SQL injection prevention | ORM and bound parameters throughout; table names in offboarding are constants | have | The SQL connector is a separate risk, below | - |
| Rate limiting | `slowapi`, in process memory. Register 10/min, widget messages per organization. None on login, widget session creation or MFA; run: 40 failed logins all gave 401. `rate_limit_per_ip` is never used | improve | Redis storage; per account and per address; trusted proxy setting, or all users share the proxy's address | 1 |
| Secure cookies | Access and refresh tokens in `localStorage`; logout does not revoke | add | Needs the dashboard and API on one site, so it waits for a domain: [decision 0008](../decisions/0008-browser-sessions.md). **Partly: logout and rotation work on the server; the cookie waits for a domain** | 6 |
| Outbound requests | Website, API and Git connectors fetch any URL, private addresses included; `httpx` follows no redirects by default | add | [Decision 0007](../decisions/0007-outbound-requests.md) | 1 |
| SQL connector | Runs a tenant's query on a tenant's URI with any SQLAlchemy driver, including `sqlite:///` paths on the worker, with `" LIMIT n"` appended as text | improve | Allow only PostgreSQL and MySQL drivers, public hosts, read-only transaction, row and time caps | 1 |

## Scalable

| Item | Current state and evidence | Verdict | Reason | Phase |
|---|---|---|---|---|
| Horizontal scaling | One uvicorn process. Uploads go to local disk; rate limits are in memory; migrations run at start | improve | Object storage, shared limits, migration step | 1 to 3 |
| Job queue | Four Celery applications share one Redis queue named `celery`. Each worker knows only its own tasks, so it discards the other's: with the embedding and billing workers of the production file both running, tasks go missing. `celery_beat` runs an app with no schedule, so daily analytics never run | improve | One application, named queues. [Decision 0002](../decisions/0002-message-broker.md) | 3, done |
| Stateless servers | Nearly: uploads and rate limits hold state | improve | As above | 2, 3 |
| Load balancing | nginx with a single upstream; no event-stream settings beyond the response header | improve | Several replicas; the host does this on a managed platform. **Done for Compose: `--scale backend=N`, drilled with one copy killed** | 7 |
| Circuit breakers | `core/ai/router.py` has a fallback chain and a 30 s timeout per model, so three dead models cost 90 s | add | Per provider, state in Redis, half-open probe, total deadline | 5 |
| Idempotency keys | None. Razorpay events are not deduplicated | add | [Decision 0006](../decisions/0006-idempotency.md) | 3, done |

## Reliable

| Item | Current state and evidence | Verdict | Reason | Phase |
|---|---|---|---|---|
| Error tracking | None | add | Sentry protocol, off unless `SENTRY_DSN` is set; scrub message text. Choice of service is the owner's. **Done, off until `SENTRY_DSN` is set. The choice of service is open** | 7 |
| Feature flags | Settings such as `billing_enabled`, `qdrant_enabled`, `mock_llm` | have | Enough. Per-tenant flags fit in `organizations.configuration`; no flag service | - |
| Health checks | `/health` is fine. `/health/ready` returns 200 when degraded, and treats "skipped" as degraded; admin and developer checks call `db.bind.text`, which does not exist | improve | 503 when a required dependency is down | 1 |
| Staging site | `docker-compose.staging.yml`, manual, no host | improve | Needs a host. Keep the file building in CI meanwhile. **The file starts now and CI starts it for every change to it. No host yet** | 7 |
| Automated backups | Script for PostgreSQL and Qdrant to S3 storage with retention; the schedule looks broken (above) | improve | Fix, alert when a backup is missing, drill. **Done** | 7 |
| Structured logging | JSON formatter with trace id; error text can carry connection strings to clients through health endpoints | improve | Redact; add organization id. **Done, with trace, organization and job ids** | 7 |
| OpenTelemetry | `core/tracing.py` only copies `X-Trace-ID` | add | FastAPI, SQLAlchemy, Redis, httpx, Celery; OTLP export off by default. **Done, off by default** | 7 |
| API timeouts | Model 30 s, reranker 2 s, connectors 30 s. `RequestTimeoutMiddleware` exists, unused. No database timeout. Qdrant checks have none | improve | Database `statement_timeout`, total chat deadline. Do not enable that middleware: it would cut streams | 2, 5 |
| Integration tests | 241 backend tests, on SQLite; store tests use mocks, which is why the retrieval defects passed. The 8 PostgreSQL tests are skipped. Run: 223 passed, 8 skipped, 10 errors | improve | PostgreSQL with pgvector in CI | 1 |
| Automated rollbacks | Images are tagged by commit; deployment is manual | later | Needs a deploy target. Roll back on failed readiness; migrations stay backward compatible. **Done as `scripts/deploy.sh`; nothing deploys by itself** | 7 |
| p95 latency | Histogram exists with a single path label; one report from August 2026 | improve | Fix the label, define objectives, alert on burn rate. **Objectives and burn-rate alerts exist; the numbers are a proposal** | 7 |

## Also evaluated

| Item | Current state and evidence | Verdict | Reason | Phase |
|---|---|---|---|---|
| Transactional outbox and inbox | `domain/event_bus.py` is in process; `publish_sync` calls async handlers without awaiting, and nothing registers them, so no handler has run | add | Events must commit with the data they describe | 3, done |
| Dead-letter queues | None; tasks return `{"status": "failed"}`, which Celery records as success | add | Quorum queue with a dead-letter exchange | 3, done |
| Retries with jitter | Fixed 60 s, three times. Connectors turn every error into `[]`, so a failed fetch is stored as "completed" with 0 chunks | improve | Raise typed errors; exponential backoff with jitter for temporary ones | 1 (errors), 3, done |
| Bulkheads, per-tenant fairness | None | add | Separate queues and workers; cap running ingestion and model calls per organization | 3, 5 |
| Backpressure, load shedding | None | add | 503 with `Retry-After` when model slots are full; refuse a sync if one is already queued | 5 |
| Embedding cache | None; each question is embedded again | add | Exact-match key: model and text hash. The vector has no tenant data, but keep the tenant in the key so timing reveals nothing | 5 |
| Semantic answer cache | None | later | Can return a wrong answer to a similar question. Needs the evaluation set first; key by tenant, chatbot and source version | 5 |
| Token and cost budgets | Monthly message limit only; usage recorded after the fact | add | Reserve before the call, settle after. The demo needs a hard cap | 4, 5 |
| CSRF protection | Not needed with bearer tokens | add | With cookies: `SameSite`, origin check, token | 6 |
| Secret and image scanning, SBOM | None | add | gitleaks, Trivy, and SBOM from the image build. **Done: grype in CI, SBOM on published images** | 1 (secrets, dependencies), 7 |
| Partitioning and retention | None; `messages` and `analytics_events` grow forever | later | Retention by plan first, with batched deletes. Partition `messages` monthly past roughly 50 million rows | 2 (retention), later |
| Zero-downtime migrations | Run at container start by every replica | improve | Separate step under an advisory lock; add, backfill, switch, drop | 1 |
| Restore drills | A restore script exists; no drill recorded | add | Quarterly, with measured time. **Done: a workflow, every three months and on changes** | 7 |
| Contracts | Both SDKs call routes that do not exist (`/widget/chatbots/{id}/messages`, `/retrieval/search`) with the API key as Bearer. Their tests mock HTTP | improve | Check in `openapi.json`; run SDK and widget tests against the real app | 2 |
| RAG evaluation in CI | `scripts/eval_reranker.py` only. The "adversarial" tests assert on mocked replies | add | Small fixed question set: retrieval hit rate every pull request, model-graded nightly | 5 |
| Accessibility | 1 `aria-` attribute in the dashboard | add | Labels, focus, contrast, axe in CI. **Done: axe finds nothing on 26 pages in both themes, checked in CI. No screen reader was used** | 6 |
| Data export and deletion | Offboarding by a platform admin. No export, and no deletion for one end customer | improve | Export as an async job; delete by `customer_id`. **Done for one customer through the API, export in the request itself. An organization still has no export of everything** | 7 (moved from 3) |
| Retired model names | `gemini-1.5-flash`, `text-embedding-004`, `claude-3-haiku-20240307` and `gpt-3.5-turbo` are shut down; `gpt-4o` and `gpt-4o-mini` stop on 2027-01-14 ([Google](https://ai.google.dev/gemini-api/docs/deprecations), [Anthropic](https://platform.claude.com/docs/en/about-claude/model-deprecations), [OpenAI](https://developers.openai.com/api/docs/deprecations)) | improve | Every model in `render.yaml` is gone | 1 |
| Kafka, Kubernetes, multi-region | None | not suitable | No load that needs them: [0001](../decisions/0001-modular-monolith.md), [0002](../decisions/0002-message-broker.md) | - |
| Agent orchestration in the product | Fixed pipeline | later | [Decision 0009](../decisions/0009-agent-orchestration.md) | 5 |
