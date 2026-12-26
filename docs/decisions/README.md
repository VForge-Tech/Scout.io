# Decisions

One short record per decision. Add a new record rather than rewriting an old
one; mark the old one superseded.

| No. | Decision | State |
|---|---|---|
| [0001](0001-modular-monolith.md) | Modular monolith with separately scaled workers | accepted |
| [0002](0002-message-broker.md) | RabbitMQ as Celery broker, Redis for cache and limits | accepted, phase 3 |
| [0003](0003-row-level-security.md) | Forced row-level security with a separate application role | accepted, phase 1 |
| [0004](0004-demo-hosting.md) | Demo hosting | proposed, needs the owner |
| [0005](0005-api-key-hashing.md) | SHA-256 lookup for API keys | accepted, phase 1 |
| [0006](0006-idempotency.md) | Idempotency at each boundary, transactional outbox | accepted, phases 1 and 3 |
| [0007](0007-outbound-requests.md) | One guarded client for tenant-supplied addresses | accepted, phase 1 |
| [0008](0008-browser-sessions.md) | Cookie sessions once there is one site | proposed, needs a domain |
| [0009](0009-agent-orchestration.md) | No agent framework in the product yet | accepted |
| [0010](0010-locked-dependencies.md) | Locked Python dependencies | accepted, phase 1 |
