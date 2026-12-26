# Webhooks

**Outbound delivery is not implemented.** An organization can register a URL
through the API below, but Scout.io sends nothing to it yet. Delivery with
signatures and retries is planned for phase 3 (see `docs/plan/README.md`).

There are two webhook surfaces:

1. **Outbound webhooks** — URLs an organization registers. Management only.
2. **Inbound webhook** — the Razorpay payment webhook that updates plan
   status (see `docs/integrations/billing-razorpay.md`).

## Outbound webhook management API

All endpoints are under `/api/v1/webhooks` and require an authenticated user
JWT (`Authorization: Bearer <access_token>`); rows are org-scoped.

| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/api/v1/webhooks` | Create a webhook for the org |
| GET | `/api/v1/webhooks` | List the org's active webhooks |
| DELETE | `/api/v1/webhooks/{webhook_id}` | Deactivate a webhook |

### Create

```bash
curl -X POST http://localhost:8000/api/v1/webhooks \
  -H "Authorization: Bearer <access_token>" \
  -H "Content-Type: application/json" \
  -d '{"url": "https://example.com/hooks/scout", "events": "sync.completed"}'
```

`events` defaults to `sync.completed`. Creating a webhook writes an audit log
entry (`webhook.created`); deleting sets `is_active = false` (soft delete) and
logs `webhook.deleted`.

### List / Delete

```bash
curl http://localhost:8000/api/v1/webhooks \
  -H "Authorization: Bearer <access_token>"

curl -X DELETE http://localhost:8000/api/v1/webhooks/{webhook_id} \
  -H "Authorization: Bearer <access_token>"
```

## Webhook model

`Webhook` (`backend/app/models/webhook.py`):

- `id` — UUID
- `organization_id` — owning org (FK, org-scoped via RLS)
- `url` — target URL (max 1024)
- `events` — event filter string (default `sync.completed`)
- `is_active` — soft-delete flag
- `secret` — reserved for signing outbound payloads
- `created_at`

## Razorpay inbound webhook (signature-verified)

Razorpay subscription events (`subscription.activated`, `subscription.charged`,
`subscription.cancelled`, `subscription.halted`) are delivered to
`POST /api/v1/webhooks/razorpay`. Every payload is verified with
`verify_webhook_signature` (`backend/app/core/billing/razorpay_client.py`):
HMAC-SHA256 of the raw body against `razorpay_webhook_secret`
(configurable via Vault secret `razorpay_webhook_secret` or
`RAZORPAY_WEBHOOK_SECRET`), constant-time comparison. Unsigned or invalid
payloads are rejected; valid events update the org's plan/status and write
audit log entries. See `docs/integrations/billing-razorpay.md`.

## Configuration

- `webhook_secret` (Vault secret, env fallback in dev) — general webhook
  signing secret (`app/core/secrets.py` → `get_webhook_secret`).
- `razorpay_webhook_secret` (Vault secret / `RAZORPAY_WEBHOOK_SECRET`) — the
  inbound Razorpay signature key.

## Operations notes

- **Testing**: Razorpay webhooks can be exercised in test mode via the Razorpay
  dashboard.
