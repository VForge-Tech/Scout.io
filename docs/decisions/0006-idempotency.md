# 0006 Idempotency and the outbox

**Decision.** Assume at-least-once everywhere and make each boundary safe to repeat.

| Boundary | Mechanism | Phase |
|---|---|---|
| API writes | `Idempotency-Key` header. Table `idempotency_keys` (organization, key) unique, with request hash, status and response; kept 24 h. Same key and body returns the stored response; different body gives 422; still running gives 409 | 3 |
| Celery tasks | Late acknowledgement. Each task claims its work with a conditional update on a state column, not a separate lock | 3 |
| Ingestion | Chunk id is `uuid5(source, content hash, occurrence)`. Upsert the new set, then delete that source's ids not in it. A crash leaves old or extra chunks, never none | 1 |
| Incoming webhooks | Table `inbound_events` (provider, event id) unique, inserted in the same transaction as the change. Razorpay sends `x-razorpay-event-id`. Ignore events older than the state already applied | 3 |
| Outgoing webhooks | Stable event id in the body and header, reused on retry; attempts recorded; receivers deduplicate | 3 |
| Razorpay add-ons | Save "reporting" before the call; if the result is unknown, look the add-on up before retrying | 3 |
| Seeding | Look up by fixed ids; running again changes nothing | 1, 4 |
| Migrations | One step per release under a PostgreSQL advisory lock | 1 |

**Outbox.** Events are inserted in the same transaction as the change they
describe. A relay reads rows with `FOR UPDATE SKIP LOCKED`, publishes with
confirms, then marks them sent. The relay may publish twice; consumers record
handled event ids (the inbox).

**Rejected.**
- Publishing after commit: loses the event if the process dies in between.
- Exactly-once delivery: not available across these systems.
- Change data capture (Debezium): needs Kafka or similar to be worthwhile.
- Occurrence number alone as chunk id: inserting a paragraph would rewrite, and
  pay to embed, everything after it.
