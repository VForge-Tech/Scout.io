# Backend notes

Layout: `api/endpoints` (HTTP) -> `domain` and `core` (logic) -> `models`.

## Sessions and tenancy

- `get_db_with_org`: the normal dependency for authenticated tenant routes.
- `get_db_admin`: cross-organization access; pair it with `require_platform_admin`.
- `get_db`: no context. Under row-level security it sees no tenant rows.
- Outside a request use the context managers in `app/db/session.py`.

The context is stored on the session and re-applied at the start of every
transaction, so it survives `commit()`. Filters on `organization_id` stay in the
queries as well; the database policy is the second line, not the only one.

Do not keep a transaction open across a model call, a download or a vector search:
call `release_connection(db, ...)` first and copy the ids you need.
`tests/postgres/test_data_path.py` checks the chat routes.

Chatbots, sources and policies are deleted with `delete()` in `core/trash.py`: the row
gets a `deletion_id` and every query stops seeing it, and a job removes it ten minutes
later. Code that needs such rows uses `show_deleted(session)`. A new way to search must
apply `deleted_sources()`, because the content stays in the index until the job has run.

Lists take `page: Page = Depends()` from `app/api/pagination.py`. The body is an
array and `X-Next-Cursor` names the next page. Store a message only after
`take_message` or `count_message`, which keep the monthly quota.

`python scripts/migrate.py` is the release step: migrations, vector table and the
application role's grants. A new tenant table needs both policies and `FORCE`;
`tests/postgres/test_tenancy.py` fails without them.

## Intentionally unauthenticated routes

`/health`, `/health/ready`, `/metrics` (must not be exposed publicly),
`/api/v1/auth/{login,demo,register,refresh,logout,mfa/verify-login}`,
`/api/v1/widget/sessions`, `/api/v1/webhooks/razorpay` (signature checked).
`tests/test_route_auth.py` fails when another one appears.

## Signing in

`core/security/sessions.py` keeps one row per sign-in. A refresh token works once; used
again after 30 seconds it ends the session. An access token is not looked up, so it stays
valid for up to 30 minutes after logout. Passwords are Argon2id; a bcrypt hash is replaced
when its owner signs in.

## Model calls and the demo

Every call to a model or embedding provider goes through `reserve()` in
`core/ai/budget.py` first and settles afterwards; that is what makes
`AI_DAILY_BUDGET_USD` a ceiling. `AIRouter` and `EmbeddingService` do it already,
together with the breaker and the timeouts. Pass the organization, whose budget pays.

Raise an `AIError` (`core/ai/errors.py`) when there is no answer; never return an
apology as one. A route that writes answers needs an answer slot
(`user_answer_slot` in `api/deps.py`). Redis lookups that chat can do without go
through `with_redis()`; limits that must hold do not. After a change to prompts,
models, search or filters, run `scripts/evaluate.py`.

A visitor of the public demo may use only what `core/demo.py` lists in `ALLOWED`.
A new route is closed to them until it is added there. Do not add one that shows
other visitors' conversations or that writes.

## Background jobs

`core/jobs.py`: `enqueue(db, kind, ...)` in the transaction of the change, and a function
registered with `@jobs.job(...)` in `app/tasks/`, in a module that `celery_app.py`
includes. Never call `.delay()` from a handler: the message can be lost or overtake the
commit. A job can run twice, so make it safe to repeat; what it leaves uncommitted
commits with its end. Raise on failure; do not return a status. An event for customers
is `emit(db, ...)` in `core/webhooks.py`. In tests, `tests/worker.py` does the jobs.

A `POST` that creates something takes `once: Once = Depends()` (`api/idempotency.py`) and
calls `once.save(...)` before its first commit.

## Logs, errors and traces

Use `logging.getLogger(__name__)`. `core/logging_config.py` adds the ids of the request or job
and takes out secrets; do not log what customers write. `core/telemetry.py` sends error
reports and traces when an address is set. A new library integration there must not send
prompts, bodies or statement values; `tests/test_telemetry.py` checks it with real events.

## Settings

Secrets come from Vault or the environment (`app/core/secrets.py`), in production only from
Vault, where an optional one may be missing. Only
`backend/.env` is read from disk, and only in development. Tests set
`SCOUT_DOTENV=off`.
