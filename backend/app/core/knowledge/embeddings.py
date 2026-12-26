from functools import lru_cache

import litellm
from litellm import embedding as litellm_embedding

from app.core.ai.budget import reserve
from app.core.config import get_settings

settings = get_settings()

MAX_BATCH = 100  # the smallest per-request limit among supported providers


class EmbeddingService:
    def __init__(self, model: str | None = None, dimensions: int | None = None):
        self.model = model or settings.embedding_model
        self.dimensions = dimensions or settings.embedding_dimension

    def embed_text(self, text: str) -> list[float]:
        if settings.mock_llm:
            return self._mock_embed(text)
        return self._embed([text])[0]

    def _embed(self, texts: list[str]) -> list[list[float]]:
        budget = reserve(self.model, texts)
        try:
            response = litellm_embedding(
                model=self.model, input=texts, dimensions=self.dimensions
            )
        except Exception as exc:
            budget.failed(exc)
            raise
        budget.settle(getattr(response, "usage", None))
        return [item["embedding"] for item in response.data]

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        if settings.mock_llm:
            return [self._mock_embed(t) for t in texts]
        vectors: list[list[float]] = []
        for start in range(0, len(texts), MAX_BATCH):
            vectors.extend(self._embed(texts[start : start + MAX_BATCH]))
        return vectors

    def embed_query(self, query: str) -> list[float]:
        return self.embed_text(query)

    def _mock_embed(self, text: str) -> list[float]:
        """Offline embedding for MOCK_LLM: hashed word counts, normalised.

        Texts that share words are close, so retrieval is deterministic and
        roughly lexical without a provider. It says nothing about the quality
        of a real embedding model.
        """
        import hashlib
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
