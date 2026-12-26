# 0006 Idempotency and the outbox

**Decision.** Assume at-least-once everywhere and make each boundary safe to repeat.

| Boundary | Mechanism | Phase |
|---|---|---|
| API writes | `Idempotency-Key` header (`app/api/idempotency.py`) on creating chatbots, sources, policies, webhooks, checkouts, and on sync. The key is inserted in the transaction that makes the change; kept 24 h. Same key and body returns the stored response; different body gives 422. A copy that arrives meanwhile waits for the first in the database, so no "still running" state can get stuck | 3 |
| Background jobs | A worker claims the row with a conditional update and renews the claim while it works. The end of the job commits in the same transaction as its result, and only if the claim still holds | 3 |
| Ingestion | Chunk id is `uuid5(source, content hash, occurrence)`. Upsert the new set, then delete that source's ids not in it. A crash leaves old or extra chunks, never none | 1 |
| Incoming webhooks | Table `inbound_events` (provider, event id) unique, inserted in the same transaction as the change. Razorpay sends `x-razorpay-event-id`. Ignore events older than the state already applied | 3 |
| Outgoing webhooks | Stable event id in the body and header, reused on retry; attempts recorded; receivers deduplicate | 3 |
| Razorpay add-ons | `report_started_at` is committed before the call; if no result was stored, the add-on is looked up before trying again | 3 |
| Seeding | Look up by fixed ids; running again changes nothing | 1, 4 |
| Migrations | One step per release under a PostgreSQL advisory lock | 1 |

**One table is outbox, inbox and dead letters.** `enqueue` adds a row to
`background_jobs` in the transaction of the change it belongs to. Every worker runs a
relay beside its work; a PostgreSQL advisory lock lets one act at a time. It marks due
rows, publishes their ids with confirms, and commits. It may publish twice; the claim
makes the second message do nothing.

| Status | `due_at` means | When it passes |
|---|---|---|
| `queued` | when to start, or to try again (1, 4, 16 minutes, up to 6 hours, with jitter) | published |
| `sent` | the message is probably lost (15 minutes) | published again |
| `running` | the worker is probably lost (2 minutes, renewed every 30 s) | published again |
| `done`, `dead` | nothing | deleted after 7 and 30 days |

So one rule covers retries, lost messages and lost workers: publish what is unfinished
and due. `unique_key` keeps a second sync of the same source out. The relay also holds
back an organization's syncs above `MAX_SYNCS_PER_ORGANIZATION`, so that one tenant
cannot fill the queue.

What still can happen twice: a worker that delivered a webhook and stopped before the
commit delivers it again, with the same event id.

**Rejected.**
- Publishing after commit: loses the event if the process dies in between.
- Exactly-once delivery: not available across these systems.
- Change data capture (Debezium): needs Kafka or similar to be worthwhile.
- Occurrence number alone as chunk id: inserting a paragraph would rewrite, and
  pay to embed, everything after it.
