# Webhooks

There are two webhook surfaces:

1. **Outbound webhooks** — URLs an organization registers; Scout.io sends events to them.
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
| POST | `/api/v1/webhooks/{webhook_id}/secret` | Replace the signing secret |
| GET | `/api/v1/webhooks/{webhook_id}/deliveries` | Deliveries with status, attempts and last error |

### Create

```bash
curl -X POST http://localhost:8000/api/v1/webhooks \
  -H "Authorization: Bearer <access_token>" \
  -H "Content-Type: application/json" \
  -d '{"url": "https://example.com/hooks/scout", "events": "sync.completed"}'
```

`events` defaults to `sync.completed`; separate several with commas. The response
holds `secret`, which is not shown again. Webhooks registered before signing existed
have none and get no events until the `/secret` route gives them one. Creating a webhook writes an audit log
entry (`webhook.created`); deleting sets `is_active = false` (soft delete) and
logs `webhook.deleted`.

### List / Delete

```bash
curl http://localhost:8000/api/v1/webhooks \
  -H "Authorization: Bearer <access_token>"

curl -X DELETE http://localhost:8000/api/v1/webhooks/{webhook_id} \
  -H "Authorization: Bearer <access_token>"
```

## Events

| Type | Sent when | `data` |
|---|---|---|
| `sync.completed` | A knowledge source was indexed | `source_id`, `chatbot_id`, `chunks` |
| `sync.failed` | A sync failed at its last attempt | `source_id`, `chatbot_id`, `error` |

```json
{"created_at":"2026-12-26T09:00:00+00:00","data":{"chatbot_id":"...","chunks":12,"source_id":"..."},"id":"evt_...","type":"sync.completed"}
```

## Delivery

A POST with that body and the headers of
[Standard Webhooks](https://www.standardwebhooks.com), so its libraries can check it:

- `webhook-id`: the event id, the same at every attempt
- `webhook-timestamp`: seconds since 1970, of this attempt
- `webhook-signature`: `v1,` and the base64 HMAC-SHA256 of `id.timestamp.body`. The
  key is the base64 part of the secret after `whsec_`

A receiver should check the signature against the raw body, refuse old timestamps,
answer 2xx within 20 seconds, and ignore an `id` it has handled: an event can arrive
more than once and out of order.

Any other answer, a redirect included, is tried again: 8 attempts over about 17 hours.
Addresses must be on the public internet, like those of knowledge sources
([decision 0007](../decisions/0007-outbound-requests.md)). Use https: the body is
signed, not encrypted.

## Webhook model

`Webhook` (`backend/app/models/webhook.py`):

- `id` — UUID
- `organization_id` — owning org (FK, org-scoped via RLS)
- `url` — target URL (max 1024)
- `events` — event filter string (default `sync.completed`)
- `is_active` — soft-delete flag
- `secret` — signs outbound events; kept readable, because signing needs it
- `created_at`

## Razorpay inbound webhook (signature-verified)

Razorpay subscription events (`subscription.activated`, `subscription.charged`,
`subscription.cancelled`, `subscription.halted`) are delivered to
`POST /api/v1/webhooks/razorpay`. Every payload is verified with
`verify_webhook_signature` (`backend/app/core/billing/razorpay_client.py`):
HMAC-SHA256 of the raw body against `razorpay_webhook_secret`
(configurable via Vault secret `razorpay_webhook_secret` or
`RAZORPAY_WEBHOOK_SECRET`), constant-time comparison. Unsigned or invalid
payloads are rejected; a repeated event id or an event older than the last one
applied changes nothing; other valid events update the org's plan/status and write
audit log entries. See `docs/integrations/billing-razorpay.md`.

## Configuration

- `razorpay_webhook_secret` (Vault secret / `RAZORPAY_WEBHOOK_SECRET`) — the
  inbound Razorpay signature key.

## Operations notes

- **Testing**: Razorpay webhooks can be exercised in test mode via the Razorpay
  dashboard.
