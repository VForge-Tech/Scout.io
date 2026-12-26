# LLM Providers & AI Routing

Scout.io abstracts LLM access through **LiteLLM** (`app/core/ai/router.py`),
which lets the platform talk to multiple providers with one interface and
provides primary → fallback → graceful error behavior. This doc covers provider
configuration, model tiers, and the fallback chain.

## Provider support

Backend secrets are read via the Vault-backed `SecretManager` (env fallback in
development). The supported providers map to these env vars (see
`docs/getting-started/environment-setup.md`):

| Provider | Env var | Notes |
|----------|---------|-------|
| OpenAI | `OPENAI_API_KEY` | Default for embeddings + chat |
| Anthropic | `ANTHROPIC_API_KEY` | Claude models |
| Google Gemini | `GEMINI_API_KEY` | `gemini/*` model ids |
| Together AI | `TOGETHER_API_KEY` | `together/*` model ids |
| Azure OpenAI | `AZURE_OPENAI_API_KEY` (+ endpoint/deployment vars) | `azure/*` model ids |
| Ollama (local) | `OLLAMA_BASE_URL`, `OLLAMA_CHAT_MODEL`, `OLLAMA_EMBEDDING_MODEL` | Local/offline models |

Optional secrets in `.env.example`: `openai_api_key`, `anthropic_api_key`,
`together_api_key`, `gemini_api_key`, `azure_openai_api_key`. Only the
providers you configure need keys; at least one is required for generation.

## Model tiers

Chatbots expose a `behaviour` field (`fast` / `balanced` / `accurate`) that
maps to configured model ids:

| Behaviour | Model (default) | Use case |
|-----------|-----------------|----------|
| `fast` | `gpt-6-luna` | Quick, cost-effective |
| `balanced` | `gpt-6-luna` | Default best balance |
| `accurate` | `gpt-6.2-sol` | Complex reasoning, highest quality |

Config in `backend/.env`:

```env
FAST_LLM_MODEL=gpt-6-luna
BALANCED_LLM_MODEL=gpt-6-luna
ACCURATE_LLM_MODEL=gpt-6.2-sol
FALLBACK_MODELS=["claude-haiku-5-5", "gemini/gemini-3.5-flash-lite"]
```

Check the names against each provider's deprecation page before a release. The
defaults were changed in December 2026 because the earlier ones had been or were
about to be shut down; they have not been called with a real key from this
repository. `temperature` is sent only when code asks for it, because some
models refuse it.

## Embeddings

Embeddings are produced through the same LiteLLM abstraction
(`app/core/knowledge/embeddings.py`):

```env
EMBEDDING_MODEL=text-embedding-3-small
EMBEDDING_DIMENSION=1536
```

For local/offline use, enable Ollama embeddings (`OLLAMA_ENABLED=true`,
`OLLAMA_EMBEDDING_MODEL=nomic-embed-text`). The `pgvector` and `Qdrant` stores
accept any embedding of the configured dimension.

## Fallback chain & graceful degradation

`AIRouter.generate()` implements a primary → fallback chain:

1. Try the primary model for the chatbot's behaviour tier.
2. On failure, step through `FALLBACK_MODELS` in order. Each model gets one
   attempt; the client library's own retries are turned off.
3. If everything fails, the caller gets status 503 with `Retry-After` and the code
   `unavailable` (in a stream, an `error` event). An outage is never stored,
   cached or returned as if it were an answer.

What limits the damage of an outage:

| Part | Behaviour |
|---|---|
| Breaker per model (`core/ai/breaker.py`) | After 5 failures in a row the model is skipped for 30 s; then one caller tries it. Shared through Redis. Refused requests (400, 422) do not count; a wrong key or a retired model does |
| Deadline | `ANSWER_DEADLINE_SECONDS` covers search, all attempts and the stream |
| Places (`core/ai/slots.py`) | At most `MAX_CONCURRENT_ANSWERS` per process and a share per organization; others get 503 `busy` at once, before the message is counted |
| Embeddings down | Search matches words instead. Such results and the answers from them are not cached |
| Vector store down | 503. The model is not asked, because an empty search would read as "no documents" |
| Redis down | Chat goes on without memory and caches, unless a spending limit is set: then it stops |

`python scripts/outage_drill.py` shows this against a real API process; results are
in [monitoring](../operations/monitoring-observability.md#results-provider-outage-2026-12-26).

Failure/fallback events increment the `scout_llm_fallback_triggers_total`
Prometheus counter (see `docs/operations/monitoring-observability.md`), so a
provider outage is visible in the LLM dashboard and alert rules
(`LLMFallbackRateHigh`).

## Cost tracking & usage

Every generation records an `LLMUsage` row (tokens from the provider, or an
estimate via `count_tokens`), including the model actually used after
fallbacks. Estimated cost is computed in `app/core/billing/pricing.py`
(paise-per-1K) and aggregated monthly by the billing Celery task — see
`docs/integrations/billing-razorpay.md`.

## Measuring answers

`backend/evaluation/questions.json` holds 40 questions about the sample documents:
30 with an answer, 6 without one, 4 attacks. CI checks the search and that the
output filters let correct answers through; its vectors are word counts, so it says
nothing about an embedding model. To compare real models:

```bash
cd backend && python scripts/evaluate.py --answers   # costs money; stops at $0.25
```

It prints right answers per group, seconds, model calls and dollars. Run it before
changing a model, the system prompt, chunk sizes or the filters.

## Mock mode (load testing)

`MOCK_LLM=true` replaces provider calls with deterministic canned responses
(120 ms sleep, hash-seeded pseudo-vectors for embeddings) so the full pipeline
can be exercised against real infra at zero API cost. Used by the load-testing
suite (`load-tests/`); see `docs/operations/monitoring-observability.md`.
