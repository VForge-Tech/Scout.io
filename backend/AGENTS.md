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

Lists take `page: Page = Depends()` from `app/api/pagination.py`. The body is an
array and `X-Next-Cursor` names the next page. Store a message only after
`take_message` or `count_message`, which keep the monthly quota.

`python scripts/migrate.py` is the release step: migrations, vector table and the
application role's grants. A new tenant table needs both policies and `FORCE`;
`tests/postgres/test_tenancy.py` fails without them.

## Intentionally unauthenticated routes

`/health`, `/health/ready`, `/metrics` (must not be exposed publicly),
`/api/v1/auth/{login,register,refresh,logout,mfa/verify-login}`,
`/api/v1/widget/sessions`, `/api/v1/webhooks/razorpay` (signature checked).
`tests/test_route_auth.py` fails when another one appears.

## Settings

Secrets come from Vault or the environment (`app/core/secrets.py`). Only
`backend/.env` is read from disk, and only in development. Tests set
`SCOUT_DOTENV=off`.
