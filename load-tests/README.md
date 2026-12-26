# Scout.io Load-Testing Suite

Locust-based load tests that exercise the widget-chat and knowledge-ingestion
pipelines under multi-org concurrency. Designed to answer:

1. **Does per-org rate limiting prevent one org from starving another?**
   (`widget_chat_locustfile.py` with the bursty/normal group split)
2. **What is the p50/p95/p99 latency of the full response pipeline and of each
   stage** (retrieval, llm_generate, session_memory, …) at 1x → 10x launch-day
   concurrency?
3. **Where is the first bottleneck** (Qdrant query latency, Postgres pool
   exhaustion, Celery worker throughput) and what is the cheapest scaling fix?

## Prerequisites

- `RATE_LIMIT_PER_SESSION=100000/minute` and `RATE_LIMIT_PER_IP=100000/minute` on
  the backend: all simulated visitors share one address and send faster than a person.
- Backend running with `MOCK_LLM=true` (or provider keys, at cost). The seed
  script and both load tests are real-network; no LLM calls are made by the
  load tests themselves.
- For the ingestion test, the backend must run with `CELERY_ENABLED=true` and a
  live Celery worker (e.g. `docker compose --profile full` brings up the worker).
- Python 3.11+ with Locust installed:

      pip install -r load-tests/requirements.txt

## 1. Seed test data

`seed.py` writes orgs + users + chatbots + widget sessions + knowledge sources
directly to the backend's Postgres (same `DATABASE_URL` the backend uses) and
emits `load-tests/seed_state.json`.

Run from the **backend** directory so `app.*` imports resolve:

    cd backend
    MOCK_LLM=true python ../load-tests/seed.py --orgs 20 --sessions 10 --sources 5

Idempotency: it always appends new orgs; re-seed with different names or wipe
before a repeat run.

## 2. Widget chat (multi-org, starvation, ramp)

Headless run with the ramp shape (1x → 10x users over 5 min, hold 5 min) and
CSV output:

    cd load-tests
    locust -f widget_chat_locustfile.py --host http://localhost:8000 \
      --headless -u 20 -r 5 --run-time 15m --csv=reports/widget_chat

`-u` sets the baseline user count; the shape scales it up to 10x. 30% of users
hammer bursty orgs, the rest drive normal orgs. Compare the `widget/bursty` vs
`widget/normal` request groups in the CSV/web UI:

- **429 failure rate** for `normal` must stay ~0 while `bursty` may be capped —
  that proves per-org limiting prevents starvation.
- **`widget/*[stage]:<stage>`** request names give per-stage percentiles.

Interactive UI (with the starvation scenario at fixed load):

    locust -f widget_chat_locustfile.py --host http://localhost:8000

## 3. Knowledge ingestion

Requires a live Celery worker:

    cd load-tests
    locust -f ingestion_locustfile.py --host http://localhost:8000 \
      --headless -u 30 -r 5 --run-time 10m --csv=reports/ingestion

Groups:
- `ingestion/create-source` — source-row insert latency
- `ingestion/dispatch-sync` — Celery dispatch latency
- `ingestion/poll-status` — sync completion polling (time-to-complete proxy)

## 4. Data path

Visitors chatting while dashboards are open, over a large history. It shows
whether requests hold database connections and whether queries use indexes.

    cd backend
    python ../load-tests/seed.py --orgs 20 --sessions 10 --sources 5 --history 5000
    cd ../load-tests
    locust -f data_path_locustfile.py --host http://localhost:8000 \
      --headless -u 40 -r 20 --run-time 45s --csv=reports/data_path

`--history 5000` adds 100,000 past sessions and 1,000,000 messages in about 40 s.
Start the API with `MOCK_LLM_LATENCY_MS=1500`: with an instant model, held
connections do not show. Set `JWT_EXPIRATION_MINUTES` high enough for the run when
seeding.

## 5. Report

Summarise the CSVs into the load-testing report section of `docs/operations/monitoring-observability.md` with:

- Environment (concurrency, ramp, MOCK_LLM, backend instance size)
- Full-pipeline p50/p95/p99 at 1x vs 10x
- Per-stage p95 table
- Starvation result: bursty vs normal 429/latency
- Ingestion throughput and sync completion times
- First bottleneck + scaling recommendation (see `backend/app/db/session.py`
  engine `pool_size`/`pool_pre_ping`, Qdrant config, Celery concurrency)