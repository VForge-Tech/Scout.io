# 0002 RabbitMQ as the Celery broker

**Decision.** Move Celery from Redis to RabbitMQ in phase 3. Keep Redis for
cache, rate limits, counters and breaker state. Keep the broker URL a setting,
so small installs can stay on Redis with documented weaker guarantees.

**Workload.** Low volume (hundreds to a few hundred thousand jobs a day), jobs
from milliseconds to minutes, no loss, retries with delay, some jobs more urgent
than others, no need to replay history.

| | RabbitMQ | Redis lists (today) | Redis Streams | NATS JetStream | Kafka |
|---|---|---|---|---|---|
| Celery support | Full | Full | No | No | No |
| Survives a broker crash | Quorum queues, written to disk on a majority | Depends on Redis persistence; can lose recent jobs | Same | Yes, replicated | Yes |
| Unfinished job after a worker dies | Redelivered when the connection drops | Redelivered after a visibility timeout (1 hour by default); a longer job runs twice | Manual claim | Yes | By offset, per partition |
| Dead letters | Built in, with a delivery limit | Build it | Build it | Build it | Build it |
| Priorities | Limited on quorum queues; separate queues are clearer | Emulated | No | No | No |
| Mixed job lengths | Good | Good | Good | Good | Poor: one slow job holds its partition |
| Operating cost | One more service | None extra | None extra | One more, plus rewriting tasks | Highest |

**Why.** It is the only option with real dead-lettering and crash recovery that
keeps the existing Celery tasks. Kafka's strength, replay to many consumers, has
no user here.

**Queues.** `ingestion` (fetch, parse), `embedding` (provider calls),
`webhooks`, `billing`, `analytics`, `default`. Urgency comes from separate queues
and workers, not from priority numbers.

**Settings that matter.** `task_default_queue_type = "quorum"`;
`worker_detect_quorum_queues` on; `task_acks_late` and
`task_reject_on_worker_lost` on; prefetch 1 for ingestion; publisher confirms.
Quorum queues rule out global QoS, so Celery autoscaling is unavailable; use
fixed concurrency. RabbitMQ 4 drops or dead-letters a message after 20
deliveries by default; set the limit explicitly, below that. Sources:
[Celery on RabbitMQ](https://docs.celeryq.dev/en/main/getting-started/backends-and-brokers/rabbitmq.html),
[quorum queues](https://www.rabbitmq.com/docs/quorum-queues).

**Consequences.** Late acknowledgement means at-least-once, so tasks must be
idempotent first ([0006](0006-idempotency.md)). Quorum queues give their full
benefit only with three nodes; one node still has disk durability and dead
letters. The demo needs no broker.

**Revisit** if several independent consumers need the same event history.
