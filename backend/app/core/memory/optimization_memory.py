from app.core.config import get_settings
from app.core.memory.keys import cache_key, count_prefix, delete_prefix
from app.core.redis_pool import get_redis_client

settings = get_settings()


class OptimizationMemory:
    def __init__(self, redis_client=None):
        if not settings.celery_enabled or not settings.redis_url:
            self.client = None
            self.ttl = settings.redis_optimization_cache_ttl
            return

        self.client = redis_client or get_redis_client()
        self.ttl = settings.redis_optimization_cache_ttl

    def get_cached_response(
        self, query: str, org_id: str, chatbot_id: str | None = None, variant: str = ""
    ) -> str | None:
        if not self.client:
            return None
        raw = self.client.get(cache_key("opt_cache", org_id, chatbot_id, variant, query))
        if raw:
            try:
                return raw.decode()
            except (UnicodeDecodeError, AttributeError):
                return None
        return None

    def cache_response(
        self,
        query: str,
        org_id: str,
        response: str,
        chatbot_id: str | None = None,
        variant: str = "",
    ):
        if not self.client:
            return
        key = cache_key("opt_cache", org_id, chatbot_id, variant, query)
        self.client.setex(key, self.ttl, response)

    def invalidate_org_cache(self, org_id: str) -> int:
        """Drop every cached answer of the organization."""
        return delete_prefix(self.client, f"opt_cache:{org_id}:")

    def count_org(self, org_id: str) -> int:
        return count_prefix(self.client, f"opt_cache:{org_id}:")
