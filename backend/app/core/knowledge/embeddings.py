import hashlib
from array import array
from functools import lru_cache

import litellm
from litellm import embedding as litellm_embedding

from app.core.ai.breaker import Breaker
from app.core.ai.budget import reserve
from app.core.ai.errors import AIUnavailableError
from app.core.config import get_settings
from app.core.redis_pool import with_redis

settings = get_settings()

# litellm.embedding() reads max_retries=0 as "not set" and tries three times.
litellm.DEFAULT_MAX_RETRIES = 0

MAX_BATCH = 100  # the smallest per-request limit among supported providers
INDEXING_TIMEOUT = 60.0  # a full batch takes longer, and nobody is waiting
QUERY_VECTORS = "query_vector"


class EmbeddingService:
    def __init__(self, model: str | None = None, dimensions: int | None = None):
        self.model = model or settings.embedding_model
        self.dimensions = dimensions or settings.embedding_dimension

    def embed_text(self, text: str, organization_id: str | None = None) -> list[float]:
        if settings.mock_llm:
            return self._mock_embed(text)
        return self._embed([text], organization_id, settings.embedding_timeout_seconds)[0]

    def _embed(
        self, texts: list[str], organization_id: str | None, timeout: float
    ) -> list[list[float]]:
        breaker = Breaker(self.model)
        if not breaker.allows():
            raise AIUnavailableError
        budget = reserve(self.model, texts, organization_id=organization_id)
        try:
            response = litellm_embedding(
                model=self.model,
                input=texts,
                dimensions=self.dimensions,
                timeout=timeout,
                max_retries=0,
            )
        except Exception as exc:
            breaker.failed(exc)
            budget.failed(exc)
            raise
        breaker.succeeded()
        budget.settle(getattr(response, "usage", None))
        return [item["embedding"] for item in response.data]

    def embed_texts(
        self, texts: list[str], organization_id: str | None = None
    ) -> list[list[float]]:
        if not texts:
            return []
        if settings.mock_llm:
            return [self._mock_embed(t) for t in texts]
        vectors: list[list[float]] = []
        for start in range(0, len(texts), MAX_BATCH):
            batch = texts[start : start + MAX_BATCH]
            vectors.extend(self._embed(batch, organization_id, INDEXING_TIMEOUT))
        return vectors

    def embed_query(self, query: str, organization_id: str | None = None) -> list[float]:
        """The vector of a question, remembered for a day.

        A vector says nothing about tenants, but the key includes the
        organization: response times must not tell one what another has asked.
        """
        if settings.mock_llm or not settings.uses_redis_memory or not organization_id:
            return self.embed_text(query, organization_id)
        raw = f"{self.model}:{self.dimensions}:{query.strip()}"
        key = f"{QUERY_VECTORS}:{organization_id}:{hashlib.sha256(raw.encode()).hexdigest()}"
        packed = with_redis(lambda c: c.get(key), default=None)
        if packed:
            return array("f", packed).tolist()
        vector = self.embed_text(query, organization_id)
        with_redis(lambda c: c.setex(key, 86400, array("f", vector).tobytes()), default=None)
        return vector

    def _mock_embed(self, text: str) -> list[float]:
        """Offline embedding for MOCK_LLM: hashed word counts, normalised.

        Texts that share words are close, so retrieval is deterministic and
        roughly lexical without a provider. It says nothing about the quality
        of a real embedding model.
        """
        import re

        values = [0.0] * self.dimensions
        for word in re.findall(r"\w+", text.lower()) or [""]:
            digest = hashlib.sha256(word.encode("utf-8")).digest()
            values[int.from_bytes(digest[:8], "big") % self.dimensions] += 1.0
        norm = sum(v * v for v in values) ** 0.5
        return [v / norm for v in values]


@lru_cache
def get_embedding_service() -> EmbeddingService:
    return EmbeddingService()
