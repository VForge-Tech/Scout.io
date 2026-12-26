# Developer Portal Guide

This guide is for developers integrating Scout.io into their own applications:
using the REST API, managing API keys, and embedding the chat widget. It merges
the previous `GUIDE.md` API reference and `ClientREADME.md` widget integration
into one corrected reference. Setup of the platform itself is covered in
`docs/getting-started/`; the API is also self-documenting at
`http://localhost:8000/docs` (Swagger) and `/redoc`.

## Developer portal pages

| Page | URL | Purpose |
|------|-----|---------|
| Dashboard | `/developer` | Overview & quick actions |
| API Keys | `/developer/api-keys` | Create/revoke API keys |
| API Docs | `/developer/docs` | Interactive API documentation |
| Widget Integration | `/developer/widget` | Generate embed code |
| API Testing | `/developer/api-test` | Test endpoints / connectivity / chatbots |

### API testing page

Three tabs:

- **Internal APIs** — pick any endpoint to call it with your auth.
- **External Connectivity** — "Run Connectivity Test" verifies PostgreSQL,
  Redis, Qdrant, OpenAI, and Anthropic reachability
  (`GET /api/v1/developer/connectivity-test`).
- **Chatbot Test** — select a chatbot, send a message, inspect the full
  pipeline response (`POST /api/v1/developer/test-chatbot/{chatbot_id}`).

## Authentication

JWT bearer tokens:

```bash
# Login
curl -X POST http://localhost:8000/api/v1/auth/login \
  -H "Content-Type: application/json" \
  -d '{"email":"you@example.com","password":"..."}'
# -> { access_token, refresh_token }

# Use the token
curl http://localhost:8000/api/v1/auth/me \
  -H "Authorization: Bearer <access_token>"
```

- `POST /api/v1/auth/refresh` — rotate access token.
- `POST /api/v1/auth/logout` — revoke the refresh token.
- `GET /api/v1/auth/me` — current user.
- `POST /api/v1/auth/mfa/*` — set up and verify TOTP two-factor auth (see
  `docs/guides/client-guide.md`).

> Accounts are provisioned by a platform admin (seeded via
> `scripts/seed_test_data.py`), or created by registering an organization at
> `POST /api/v1/auth/register`.

## API reference

Base URL: `/api/v1` (see `backend/app/api/router.py`).

### Chatbots

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/api/v1/chatbots` | List org chatbots |
| POST | `/api/v1/chatbots` | Create chatbot (name, behavior tier, sources) |
| GET | `/api/v1/chatbots/{chatbot_id}` | Get chatbot |
| PATCH | `/api/v1/chatbots/{chatbot_id}` | Update chatbot (rename, tier, sources, config) |
| DELETE | `/api/v1/chatbots/{chatbot_id}` | Delete chatbot |

### Knowledge sources

Sources are namespaced under the chatbot that owns them:

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/api/v1/chatbots/{chatbot_id}/knowledge-sources` | List sources |
| POST | `/api/v1/chatbots/{chatbot_id}/knowledge-sources` | Create source (website / file / sql / api / git) |
| GET | `/api/v1/chatbots/{chatbot_id}/knowledge-sources/{source_id}` | Get source + sync status |
| DELETE | `/api/v1/chatbots/{chatbot_id}/knowledge-sources/{source_id}` | Delete source |
| POST | `/api/v1/chatbots/{chatbot_id}/knowledge-sources/{source_id}/sync` | Trigger sync |

### Policies

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/api/v1/chatbots/{chatbot_id}/policies` | List policies |
| POST | `/api/v1/chatbots/{chatbot_id}/policies` | Create source_filter / content_filter |
| DELETE | `/api/v1/chatbots/{chatbot_id}/policies/{policy_id}` | Delete policy |

### Widget API (public)

| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/api/v1/widget/sessions` | Create session (returns short-lived JWT) |
| POST | `/api/v1/widget/messages` | Send message, get AI response (session token) |

### Developer API

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/api/v1/developer/api-keys` | List API keys |
| POST | `/api/v1/developer/api-keys` | Create API key |
| DELETE | `/api/v1/developer/api-keys/{key_id}` | Revoke API key |
| GET | `/api/v1/developer/widget-snippet` | Get embed code |
| POST | `/api/v1/developer/api-test` | Test any endpoint |
| GET | `/api/v1/developer/connectivity-test` | Check external services |
| GET | `/api/v1/developer/endpoints` | List testable endpoints |
| POST | `/api/v1/developer/test-chatbot/{chatbot_id}` | Full pipeline chatbot test |

### Admin API (platform admins only)

See `docs/guides/admin-guide.md` for the full list. Headline endpoints:
`GET /api/v1/admin/organizations`, `PATCH|DELETE /api/v1/admin/organizations/{org_id}`,
`POST /api/v1/admin/organizations/{org_id}/offboard[/confirm]`,
`GET /api/v1/admin/stats`, `GET /api/v1/admin/audit-logs`,
`GET /api/v1/admin/health`, `GET/PUT /api/v1/admin/system-config`.

## API keys

Keys use the `sco_` prefix and authenticate via header:

```bash
curl -H "X-API-Key: sco_xxxxxxxxxxxx" http://localhost:8000/api/v1/chatbots
```

Create at `/developer/api-keys` or `POST /api/v1/developer/api-keys`; the full
key is shown once at creation. It lasts up to 365 days and can be revoked at any
time. The list shows when a key was last used; single requests are not audited.

A key acts as the user who created it, inside that user's organization, and stops
working when the user is disabled. It is refused (403) for key management, second
factor, billing and platform admin routes. `Authorization: Bearer sco_...` works too.

## Limits

Over a limit the API answers 429 with `Retry-After`. Counters are shared through
Redis; if Redis is down, each process counts for itself.

| What | Default | Setting |
|---|---|---|
| Sign-in requests per address | 20/minute | `RATE_LIMIT_LOGIN` |
| Wrong passwords per account and address | 10/15 minutes | `LOGIN_FAILURES_PER_ADDRESS` |
| Wrong passwords per account, all addresses | 100/hour | `LOGIN_FAILURES_PER_ACCOUNT` |
| Wrong second-factor codes per user | 5/15 minutes | `MFA_FAILURES_PER_USER` |
| Registrations per address | 10/minute | `RATE_LIMIT_REGISTER` |
| Widget sessions per address | 100/minute | `RATE_LIMIT_PER_IP` |
| Widget messages per visitor | 20/minute | `RATE_LIMIT_PER_SESSION` |
| Widget messages per organization | 1000/minute | `RATE_LIMIT_PER_ORG` |

Behind a proxy set `TRUSTED_PROXY_COUNT`, or all callers count as one address.

## Embedding the widget

The [user manual](../../USERMANUAL.md#6-put-it-on-your-site) has the code, all options, single-page
applications, content security policies and what to do when something does not work. For developers:

- The first message creates a session (`POST /api/v1/widget/sessions`). Its token lives in the page's
  memory, so a reload starts a new conversation. When the token runs out, the widget gets a new one.
- The token identifies one conversation and gives no access to accounts.
- The API answers every origin on `/api/v1/widget/`, and only there.
- `ScoutWidget.init` draws inside a shadow root in `#scout-widget-root`: the page's styles do not
  reach it.
- Without the widget: call `POST /widget/sessions`, then `POST /widget/messages`, or
  `/widget/messages/stream` for server-sent events.

## Common workflow

```bash
# 1. Create a chatbot
curl -X POST http://localhost:8000/api/v1/chatbots \
  -H "Authorization: Bearer <token>" -H "Content-Type: application/json" \
  -d '{"name":"Support Bot","behaviour":"balanced"}'

# 2. Add a knowledge source
curl -X POST http://localhost:8000/api/v1/chatbots/{chatbot_id}/knowledge-sources \
  -H "Authorization: Bearer <token>" -H "Content-Type: application/json" \
  -d '{"name":"FAQ","type":"website","content_url":"https://example.com/faq"}'

# 3. Test the pipeline
curl -X POST http://localhost:8000/api/v1/developer/test-chatbot/{chatbot_id} \
  -H "Authorization: Bearer <token>" -H "Content-Type: application/json" \
  -d '{"message":"What do you do?"}'

# 4. Embed the widget (or POST /widget/sessions + /widget/messages directly)
```

## Related

- `docs/integrations/llm-providers.md` — model tiers and fallback behavior
- `docs/integrations/webhooks.md` — event notifications
- `docs/architecture/system-architecture.md` — pipeline internals
- `sdk/` — JavaScript and Python SDK READMEs