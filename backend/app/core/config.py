import os
from functools import lru_cache
from typing import ClassVar

from pydantic_settings import BaseSettings

from app.core.secrets import get_secret_manager, init_secret_manager


class Settings(BaseSettings):
    app_name: str = "Scout.io"
    debug: bool = False

    # These will be populated from Vault/env at runtime
    database_url: str = ""
    # Owner role for migrations. When unset, database_url is used for both.
    migration_database_url: str | None = None
    # Connections each process may hold. Instances times (size + overflow) must
    # stay below the server's max_connections.
    db_pool_size: int = 10
    db_max_overflow: int = 10
    db_pool_timeout_seconds: int = 10
    db_pool_recycle_seconds: int = 1800
    # The server stops a statement that runs longer. 0 turns it off; workers with
    # heavy reports may need more.
    db_statement_timeout_ms: int = 30_000
    redis_url: str = ""
    qdrant_url: str = ""
    qdrant_api_key: str | None = None

    jwt_secret: str = ""
    jwt_algorithm: str = "HS256"
    jwt_expiration_minutes: int = 30
    jwt_refresh_expire_days: int = 7

    openai_api_key: str | None = None
    anthropic_api_key: str | None = None
    together_api_key: str | None = None
    gemini_api_key: str | None = None
    azure_openai_api_key: str | None = None

    embedding_model: str = "text-embedding-3-small"
    embedding_dimension: int = 1536
    qdrant_collection: str = "scout_knowledge"

    fast_llm_model: str = "gpt-6-luna"
    balanced_llm_model: str = "gpt-6-luna"
    accurate_llm_model: str = "gpt-6.2-sol"
    fallback_models: list[str] = ["claude-haiku-5-5", "gemini/gemini-3.5-flash-lite"]

    max_context_tokens: int = 4096
    max_response_tokens: int = 1024
    top_k_retrieval: int = 5

    redis_session_ttl_seconds: int = 3600
    redis_knowledge_cache_ttl: int = 300
    redis_optimization_cache_ttl: int = 600

    celery_broker_url: str = ""
    celery_result_backend: str = ""  # optional; no task result is read
    # A job whose worker gave no sign for this long is started again elsewhere.
    job_lease_seconds: int = 120
    # Sources of one organization being indexed at the same time.
    max_syncs_per_organization: int = 2

    # Razorpay billing (test-mode keys; provisioned via Vault in production)
    razorpay_key_id: str | None = None
    razorpay_key_secret: str | None = None
    razorpay_webhook_secret: str | None = None

    # Billing feature flag. Disabled by default (testing/dev builds) so plan
    # limits are not enforced and checkout/webhook endpoints return 503.
    # Enable with BILLING_ENABLED=true in production.
    billing_enabled: bool = False

    cors_origins: list[str] = ["http://localhost:3000", "http://localhost:8000"]

    rate_limit_per_ip: str = "100/minute"
    rate_limit_per_org: str = "1000/minute"
    rate_limit_per_session: str = "20/minute"  # messages from one widget visitor
    rate_limit_login: str = "20/minute"
    rate_limit_register: str = "10/minute"
    login_failures_per_address: str = "10/15 minutes"
    login_failures_per_account: str = "100/hour"
    mfa_failures_per_user: str = "5/15 minutes"
    # Proxies in front of the API that append to X-Forwarded-For. With 0 the
    # header is ignored. Too high a number lets callers choose their address.
    trusted_proxy_count: int = 0
    # Internal hosts that knowledge sources may still read, for self-hosted
    # installs. Every tenant can then reach them.
    outbound_allow_private_hosts: list[str] = []

    # Dollars all model calls together may cost per UTC day. Unset means no
    # ceiling. With one, calls are refused while Redis cannot be reached.
    ai_daily_budget_usd: float | None = None
    # The same for each organization.
    ai_daily_budget_per_org_usd: float | None = None

    # One attempt at one model, and everything done for one answer together.
    llm_timeout_seconds: float = 30.0
    answer_deadline_seconds: float = 60.0
    embedding_timeout_seconds: float = 10.0
    # Answers written at the same time by one process, which has 40 threads.
    max_concurrent_answers: int = 32
    max_concurrent_answers_per_org: int = 24

    # Public demo: visitors enter one read-only organization without an account.
    demo_enabled: bool = False
    rate_limit_demo_sign_in: str = "20/hour"
    demo_messages_per_visitor: str = "20/hour"
    demo_messages_per_address: str = "60/hour"
    # Off on a deployment that exists only for the demo.
    registration_enabled: bool = True
    # /metrics has no sign-in; turn it off where the API faces the internet
    # without a proxy that blocks it.
    expose_metrics: bool = True
    expose_docs: bool = True

    # What the embed code on customers' sites refers to.
    public_api_url: str = os.getenv("RENDER_EXTERNAL_URL", "")
    widget_script_url: str = "https://vforge-tech.github.io/Scout.io/widget/v1/scout-widget.js"

    # Conversation memory and answer caches in Redis. Follows celery_enabled
    # unless set, because installs without Redis turn that off.
    redis_memory_enabled: bool | None = None

    # Feature flags (default ON for backward compatibility)
    qdrant_enabled: bool = True
    litellm_enabled: bool = True
    celery_enabled: bool = True

    # Load-test mode: replace LLM/embedding provider calls with deterministic
    # canned responses so load tests exercise the full pipeline without real
    # API cost / rate limits. Enable with MOCK_LLM=true (never in production).
    mock_llm: bool = False
    # How long the canned model takes to answer. Real models take seconds.
    mock_llm_latency_ms: int = 120

    # Optional pgvector fallback
    pgvector_enabled: bool = False

    # Observability. Without an address nothing is sent; see core/telemetry.py.
    sentry_dsn: str = ""
    otel_exporter_otlp_endpoint: str = ""
    # The commit this process was built from, for error reports and traces.
    release: str = os.getenv("RENDER_GIT_COMMIT", "")
    grafana_base_url: str = "http://grafana:3000"

    # Optional Ollama local LLM
    ollama_enabled: bool = False
    ollama_base_url: str = "http://localhost:11434"
    ollama_embedding_model: str = "nomic-embed-text"
    ollama_chat_model: str = "llama3.2"

    # Cross-encoder reranker (services/reranker). When enabled, the knowledge
    # retrieval step re-ranks Qdrant's top-K candidates with the reranker before
    # they feed the context builder. Disable globally here or per-chatbot via the
    # chatbot's config JSON (`{"reranker_enabled": false}`).
    reranker_enabled: bool = False
    reranker_url: str = "http://reranker:8082"
    reranker_timeout_ms: int = 2000
    reranker_retries: int = 1
    reranker_max_candidates: int = 10

    # Docker compose profile selection
    deployment_profile: str = "full"  # "full" or "minimal"

    # backend/.env is loaded into the environment by app.core.secrets.
    model_config = {"extra": "allow"}

    def __init__(self, **kwargs):
        # Initialize secret manager before calling parent init
        secret_manager = get_secret_manager()
        # Populate secret fields from Vault/env
        secrets = {
            "database_url": secret_manager.get_database_url(),
            "migration_database_url": secret_manager.get_secret("migration_database_url"),
            "redis_url": secret_manager.get_redis_url(),
            "qdrant_url": secret_manager.get_qdrant_url(),
            "qdrant_api_key": secret_manager.get_qdrant_api_key(),
            "jwt_secret": secret_manager.get_jwt_secret(),
            "openai_api_key": secret_manager.get_openai_api_key(),
            "anthropic_api_key": secret_manager.get_anthropic_api_key(),
            "together_api_key": secret_manager.get_together_api_key(),
            "gemini_api_key": secret_manager.get_gemini_api_key(),
            "azure_openai_api_key": secret_manager.get_azure_openai_api_key(),
            "celery_broker_url": secret_manager.get_celery_broker_url(),
            "celery_result_backend": secret_manager.get_celery_result_backend(),
            "razorpay_key_id": secret_manager.get_razorpay_key_id(),
            "razorpay_key_secret": secret_manager.get_razorpay_key_secret(),
            "razorpay_webhook_secret": secret_manager.get_razorpay_webhook_secret(),
        }
        # Merge with any provided kwargs (kwargs takes precedence)
        merged = {**secrets, **kwargs}
        super().__init__(**merged)
        if self.qdrant_enabled and not self.qdrant_url:
            raise RuntimeError("Set QDRANT_URL (in production in Vault), or QDRANT_ENABLED=false")

    @property
    def uses_redis_memory(self) -> bool:
        wanted = self.redis_memory_enabled
        return bool(self.redis_url) and (self.celery_enabled if wanted is None else wanted)


@lru_cache
def get_settings() -> Settings:
    return Settings()
