# 0002 RabbitMQ as the Celery broker

**Decision.** Move Celery from Redis to RabbitMQ in phase 3 (done). Keep Redis for
cache, rate limits, counters and breaker state. Keep the broker URL a setting,
so small installs can stay on Redis with slower recovery.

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

**Queues.** `ingestion`, `webhooks`, `billing`, `analytics`, and `celery` for the
rest (the name the earlier release used, so its last messages are still read).
There is no separate `embedding` queue: a sync embeds in the same job. Urgency
comes from separate queues and workers, not from priority numbers.

**The database decides, the broker delivers.** A message holds only the id of a row
in `background_jobs` ([0006](0006-idempotency.md)). Retries, their times, dead
letters and the daily schedule live in that table. This replaces three things this
decision first planned to take from RabbitMQ and Celery:

- a dead-letter exchange: `status = 'dead'` keeps the job with its error, and an
  admin can run it again
- delayed messages: on quorum queues they need 28 extra queues and topic exchanges
- Celery beat: the relay adds the daily jobs, once, however many workers run

It also makes a lost message harmless, so staying on Redis costs only delay.

**Settings that matter** (`app/celery_app.py`). Quorum queues with a delivery limit
of 5; late acknowledgement and prefetch 1, so a stopped worker's waiting messages go
to another; publisher confirms with a 5 s limit; a job may take 25 minutes, below
RabbitMQ's 30 for an unacknowledged message. Quorum queues rule out global QoS, so
Celery autoscaling is unavailable; use fixed concurrency. Sources:
[Celery on RabbitMQ](https://docs.celeryq.dev/en/main/getting-started/backends-and-brokers/rabbitmq.html),
[quorum queues](https://www.rabbitmq.com/docs/quorum-queues).

**Consequences.** Jobs run at least once, so they must be safe to repeat. A
dead worker is noticed after `JOB_LEASE_SECONDS` (2 minutes), on either broker. The
table takes a few writes per job, which is small at this volume. Quorum queues give
their full benefit only with three nodes. The demo needs no broker.

**Revisit** if several independent consumers need the same event history.
