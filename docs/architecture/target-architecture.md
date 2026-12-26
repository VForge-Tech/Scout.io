# Target architecture

Where the system is going. What runs today is described in
[system-architecture.md](system-architecture.md); the difference is in the
[gap analysis](../plan/gap-analysis.md).

## Overview

```mermaid
flowchart LR
  subgraph Browser
    D[Dashboard<br/>static files]
    W[Widget on<br/>customer site]
    S[SDK or API client]
  end
  CDN[CDN] --> D
  CDN --> W
  D & W & S --> LB[Load balancer, TLS]
  LB --> API[API replicas<br/>stateless]
  API --> PG[(PostgreSQL<br/>forced RLS)]
  API --> R[(Redis<br/>cache, limits,<br/>budgets, breakers)]
  API --> V[(Vector store<br/>pgvector or Qdrant)]
  API --> RR[Reranker]
  API --> LLM[Model providers]
  PG -- outbox --> RL[Relay]
  RL --> MQ[[RabbitMQ<br/>quorum queues, job ids only]]
  MQ --> WI[Ingestion and<br/>embedding workers]
  MQ --> WG[Webhook, billing,<br/>analytics workers]
  WI --> V
  WI --> PG
  WI --> OBJ[(Object storage)]
  API --> OBJ
  WG --> PG
  WG --> EXT[Customer endpoints]
  API & WI & WG -. OTLP, metrics .-> OBS[Traces, metrics,<br/>logs, errors]
```

## Data flow

**Question.** Check token, limits and budget; store the message; close the
database session. Look in the answer cache (organization, chatbot, source
version, question). Retrieve with organization and chatbot filters; rerank. Call
the model through the breaker under one deadline; stream tokens. Open a new short
session to store the reply and usage, and settle the budget. No database
connection is held while the model is writing.

**Source.** The API stores the row and an outbox event in one transaction. The
relay publishes it. A worker fetches through the guarded client, parses, and
splits; computes ids from content; embeds only new chunks; upserts; deletes
stale ones; bumps the source version, which retires cached answers; emits
`sync.completed`, which becomes a webhook.

## Failure modes

| Failure | What the user sees | What the system does |
|---|---|---|
| Model provider down | Answer from the fallback, or a clear "try again" message in seconds | Breaker opens; no waiting on known-dead providers |
| All providers down | The same message, no charge | 503 with `Retry-After`; alert |
| Reranker down | Slightly worse ranking | Skips it (already so) |
| Redis down | Signed-in use continues without cache. Public demo refuses | Limits fall back to per-process; budgets fail closed |
| Vector store down | "Search is unavailable", not an invented answer | Not ready only if the store is required |
| RabbitMQ down | Sync shows as queued | Outbox holds events and drains later |
| Worker dies | Sync takes longer | Redelivery; idempotent task |
| Bad document | Source marked failed with a reason | Dead letter after the retry limit |
| PostgreSQL down | 503 | `/health/ready` is 503; replicas are taken out |
| One tenant floods | Only that tenant gets 429 | Limits and concurrency caps per organization |
| Bug forgets a tenant filter | Missing data, never another tenant's | Database policy returns no rows |

## Scaling path

Loads are the assumptions in the [plan](../plan/README.md#target-load-assumptions-not-measurements).

| Stage | Shape | Change when |
|---|---|---|
| Demo | One API process; pgvector in the same database; no worker | - |
| Launch | 2 or more API replicas; 1 ingestion and 1 general worker; one RabbitMQ node; pgvector with an HNSW index | p95 before the model call passes 500 ms, or queue age passes 2 min |
| Growth | Replicas scale on open streams; workers scale on queue age; PgBouncer; read replica for analytics; three RabbitMQ nodes | Connections near `max_connections`; analytics slows chat |
| Beyond | Qdrant for vectors, sharded by organization; monthly partitions for `messages`; separate parsing service | Vector index no longer fits in memory; `messages` near 50 million rows |

pgvector first because one database means one backup, one restore and the same
row-level security. Qdrant stays supported for larger installs; it has no
row-level security, so its organization filter is mandatory in code.
