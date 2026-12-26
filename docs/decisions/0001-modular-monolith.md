# 0001 Modular monolith with separately scaled workers

**Decision.** One backend codebase and image, started in different roles: API,
ingestion worker, general worker, scheduler. The reranker stays separate.

**Why.** The first bottleneck measured so far is thread queueing in one API
process, which more replicas fix. Splitting the code would add network calls,
partial failure and versioned contracts between parts that share every table.
The reranker is a fair exception: it needs a machine-learning runtime and about
1 GB of memory, and the API works without it.

**Rejected.**
- Microservices now: no team or load boundary to follow.
- Kubernetes now: one to three instances of a few containers do not need it.

**What would justify extracting a part**

| Candidate | Evidence needed |
|---|---|
| Document parsing | Parser crashes or memory use affect other jobs, or parsers need an isolated sandbox. Most likely first |
| Chat streaming | Open streams, not requests, set the replica count, and API latency suffers after moving to more replicas |
| Webhook delivery | Slow customer endpoints hold more than a quarter of worker time despite their own queue |
| Billing | A compliance boundary, not load |
| Kubernetes | More than about ten instances, or autoscaling on queue depth that the host cannot do |
