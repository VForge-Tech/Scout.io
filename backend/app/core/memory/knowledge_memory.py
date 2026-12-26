import json

from app.core.config import get_settings
from app.core.memory.keys import cache_key, count_prefix, delete_prefix
from app.core.redis_pool import get_redis_client, with_redis

settings = get_settings()


class KnowledgeMemory:
    def __init__(self, redis_client=None):
        if not settings.uses_redis_memory:
            self.client = None
            self.ttl = settings.redis_knowledge_cache_ttl
            return

        self.client = redis_client or get_redis_client()
        self.ttl = settings.redis_knowledge_cache_ttl

    def _make_key(
        self, query: str, organization_id: str, chatbot_id: str | None, variant: str
    ) -> str:
        return cache_key("knowledge_cache", organization_id, chatbot_id, variant, query)

    def get_cached_chunks(
        self,
        query: str,
        organization_id: str,
        chatbot_id: str | None = None,
        variant: str = "",
    ) -> list[dict] | None:
        if not self.client:
            return None
        key = self._make_key(query, organization_id, chatbot_id, variant)
        raw = with_redis(lambda c: c.get(key), None, self.client)
        if raw:
            try:
                return json.loads(raw)
            except (json.JSONDecodeError, TypeError):
                return None
        return None

    def cache_chunks(
        self,
        query: str,
        organization_id: str,
        chunks: list[dict],
        chatbot_id: str | None = None,
        variant: str = "",
    ):
        if not self.client:
            return
        key = self._make_key(query, organization_id, chatbot_id, variant)
        with_redis(lambda c: c.setex(key, self.ttl, json.dumps(chunks)), None, self.client)

    def purge_org(self, organization_id: str) -> int:
        """Drop every cached retrieval of the organization."""
        return delete_prefix(self.client, f"knowledge_cache:{organization_id}:")

    def count_org(self, organization_id: str) -> int:
        return count_prefix(self.client, f"knowledge_cache:{organization_id}:")
