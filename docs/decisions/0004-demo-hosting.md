# 0004 Demo hosting

**State.** Decided on 2026-12-26: option A, the free plan, with Neon Free and Upstash
Free. The owner keeps it free and accepts the wait: after 17 idle minutes the first
answer took 110 s (one measurement), later ones 0.2 s.

**Found.** The published site points at `scout-backend-arfb.onrender.com`. Its
`/health` gave no response within 110 seconds on 2026-12-26. The owner's Render
workspace has no Scout.io service, so there is nothing to wake or redeploy: the
backend has to be created. `render.yaml` cannot
be deployed as written: Render has no free background workers
([docs](https://render.com/docs/free)). It was rewritten in phase 4 for option A or
B: one web service, no worker.

**The demo needs** one small web process (299 MB resident after import on
Windows, so 512 MB is tight but workable with one process), PostgreSQL with
pgvector, and Redis for limits and the spend counter. No worker: the documents
are indexed when the demo is seeded.

Prices read on 2026-12-26; check again before paying.

| | A. Render free | B. Render paid web | C. Fly.io | D. Google Cloud Run |
|---|---|---|---|---|
| Web process | $0, 512 MB, 0.1 CPU | $7 a month, 512 MB | $3.69 (512 MB) or $6.70 (1 GB) a month if always on | Free monthly allowance: 180,000 vCPU-seconds, 360,000 GiB-seconds |
| First request after idle | Sleeps after 15 min, 110 s to wake (measured) | None | None if always on | Not measured; depends on image size and a 14 s import |
| Worker later | From $7 | From $7 | Another machine, same rates | Worker pools, at least one always running |
| Notes | 750 hours a month | Simplest; `render.yaml` exists | Card needed; new accounts get a small credit | Card needed; most setup |

Database and Redis for all: Neon Free (1 GB per project, pgvector included,
sleeps after 5 min and resumes in under a second) and Upstash Free (250 MB,
500,000 commands a month). Render's own free PostgreSQL is deleted after 30 days
plus a grace period, so it does not suit a link on a job application.
Sources: [Render pricing](https://render.com/pricing),
[Fly pricing](https://fly.io/docs/about/pricing/),
[Cloud Run pricing](https://cloud.google.com/run/pricing),
[Neon plans](https://neon.com/pricing),
[Upstash pricing](https://upstash.com/pricing/redis).

**Recommendation.** B with Neon Free and Upstash Free: $7 a month plus the model
cap. A recruiter who waits a minute usually leaves. A is the zero-cost fallback,
with a page that says the server is waking.

**Model.** `gemini/gemini-3.5-flash-lite` for chat and
`gemini/gemini-embedding-2` for embeddings; both have a free tier, and no
shutdown date is announced. A free-tier key without billing attached is itself a
hard ceiling, and is the safest way to begin.

**Must be true before the link is published**
- [x] `seed-public` is gone and the old demo account is disabled wherever it was seeded (migration 0014)
- [x] Demo sign-in issues a 30 minute session limited to the demo organization; no password exists
- [x] Demo data is read-only, enforced on the server and tested for every write route
- [x] Limits per visitor and per address, stored in Redis
- [x] Daily spend cap checked before each call; when Redis is down, refuse
- [x] Clear messages for cap reached, cold start and outage
- [x] The page says it is a demo with sample documents; nothing is mocked and presented as live
- [x] `/metrics` and `/docs` are deliberately exposed or not: `/docs` yes, `/metrics` no
- [ ] The dashboard and widget work from the published origin on a phone (the widget answered there at phone size in a desktop browser on 2026-12-26; a real phone is still to be tried)
- [x] The caller's address is right behind the host's proxies ([how](../getting-started/demo-deployment.md#public-demo-on-render); measured from one network)
- [ ] The sample questions get good answers from the real model
