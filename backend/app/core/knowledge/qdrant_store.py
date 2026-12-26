import logging
from uuid import UUID

from qdrant_client import QdrantClient
from qdrant_client.http import models as qdrant_models

from app.core.ai.errors import AIBudgetError, AIUnavailableError
from app.core.config import get_settings
from app.core.knowledge.embeddings import EmbeddingService
from app.core.metrics import KEYWORD_RETRIEVALS

settings = get_settings()
logger = logging.getLogger(__name__)


def _equals(key: str, value: str) -> qdrant_models.FieldCondition:
    return qdrant_models.FieldCondition(key=key, match=qdrant_models.MatchValue(value=value))


class QdrantStore:
    degraded = False

    def __init__(
        self,
        collection_name: str | None = None,
        embedding_service: EmbeddingService | None = None,
    ):
        if not settings.qdrant_enabled:
            self.client = None
            self.collection_name = collection_name or settings.qdrant_collection
            self.embedding_service = embedding_service or EmbeddingService()
            return
        
        self.client = QdrantClient(
            url=settings.qdrant_url, api_key=settings.qdrant_api_key, timeout=10
        )
        self.collection_name = collection_name or settings.qdrant_collection
        self.embedding_service = embedding_service or EmbeddingService()

    def ensure_collection(self):
        if not self.client:
            return
        if self.client.collection_exists(self.collection_name):
            return
        self.client.create_collection(
            collection_name=self.collection_name,
            vectors_config=qdrant_models.VectorParams(
                size=self.embedding_service.dimensions,
                distance=qdrant_models.Distance.COSINE,
            ),
        )
        for field in ("organization_id", "chatbot_id", "source_id"):
            self.client.create_payload_index(
                self.collection_name, field, qdrant_models.PayloadSchemaType.KEYWORD
            )

    def replace_source(
        self,
        source_id: str,
        organization_id: str,
        chunks: list[tuple[str, str, dict]],
    ) -> None:
        """Make the store hold exactly these ``(id, text, metadata)`` chunks for a source."""
        if not self.client:
            return
        self.ensure_collection()
        mine = [_equals("source_id", source_id), _equals("organization_id", organization_id)]
        known = self._ids(qdrant_models.Filter(must=mine))
        new = [chunk for chunk in chunks if chunk[0] not in known]
        vectors = self.embedding_service.embed_texts([c[1] for c in new], organization_id) if new else []

        points = [
            qdrant_models.PointStruct(
                id=chunk_id,
                vector=vector,
                payload={
                    **{k: str(v) if isinstance(v, UUID) else v for k, v in metadata.items()},
                    "text": body,
                    "source_id": source_id,
                    "organization_id": organization_id,
                    "chatbot_id": str(metadata.get("chatbot_id") or ""),
                    "chunk_index": metadata.get("chunk_index", 0),
                },
            )
            for (chunk_id, body, metadata), vector in zip(new, vectors, strict=True)
        ]
        for start in range(0, len(points), 256):
            self.client.upsert(self.collection_name, points[start : start + 256])
        # Stale points go last: a crash in between leaves extra chunks, never none.
        self.client.delete(
            self.collection_name,
            points_selector=qdrant_models.FilterSelector(
                filter=qdrant_models.Filter(
                    must=mine,
                    must_not=[qdrant_models.HasIdCondition(has_id=[c[0] for c in chunks])],
                )
            ),
        )

    def _ids(self, condition: qdrant_models.Filter) -> set[str]:
        found: set[str] = set()
        offset = None
        while True:
            points, offset = self.client.scroll(
                self.collection_name,
                scroll_filter=condition,
                limit=1000,
                offset=offset,
                with_payload=False,
            )
            found.update(str(point.id) for point in points)
            if offset is None:
                return found

    def search(
        self,
        query: str,
        top_k: int = 5,
        organization_id: str | None = None,
        chatbot_id: str | None = None,
        score_threshold: float | None = None,
    ) -> list[dict]:
        if not self.client:
            return []
        
        if not organization_id:
            raise ValueError("organization_id is required")
        must = [_equals("organization_id", organization_id)]
        if chatbot_id:
            must.append(_equals("chatbot_id", chatbot_id))
        tenant_filter = qdrant_models.Filter(must=must)

        self.degraded = False
        try:
            query_vector = self.embedding_service.embed_query(query, organization_id)
            search_result = self.client.query_points(
                collection_name=self.collection_name,
                query=query_vector,
                limit=top_k,
                query_filter=tenant_filter,
                score_threshold=score_threshold,
            ).points
        except AIBudgetError:
            raise
        except Exception as exc:
            logger.error("Vector search failed, trying keyword match: %s", exc)
            self.degraded = True
            return self._keyword_search(query, top_k, tenant_filter)

        return [
            {
                "id": str(hit.id),
                "score": hit.score,
                "text": hit.payload.get("text", ""),
                "source_id": hit.payload.get("source_id", ""),
                "chunk_index": hit.payload.get("chunk_index", 0),
                "metadata": {k: v for k, v in hit.payload.items() if k != "text"},
            }
            for hit in search_result
        ]

    def _keyword_search(
        self,
        query: str,
        top_k: int,
        tenant_filter: qdrant_models.Filter,
    ) -> list[dict]:
        keywords = query.lower().split()
        try:
            if not self.client.collection_exists(self.collection_name):
                self.degraded = False
                return []  # nothing was ever indexed
            scroll_result = self.client.scroll(
                collection_name=self.collection_name,
                scroll_filter=tenant_filter,
                limit=1000,
            )
        except Exception as exc:
            # An empty result would read as "there are no documents about this".
            logger.error("Vector store unavailable: %s", exc)
            raise AIUnavailableError from exc

        KEYWORD_RETRIEVALS.inc()
        points = scroll_result[0]
        scored = []

        for point in points:
            text = (point.payload.get("text", "") or "").lower()
            score = sum(1 for kw in keywords if kw in text) / max(len(keywords), 1)
            if score > 0:
                scored.append((score, point))

        scored.sort(key=lambda x: -x[0])
        scored = scored[:top_k]

        return [
            {
                "id": str(point.id),
                "score": score,
                "text": point.payload.get("text", ""),
                "source_id": point.payload.get("source_id", ""),
                "chunk_index": point.payload.get("chunk_index", 0),
                "metadata": {k: v for k, v in point.payload.items() if k != "text"},
            }
            for score, point in scored
        ]

    def delete_source_chunks(self, source_id: str) -> None:
        self._delete_where("source_id", source_id)

    def delete_organization_chunks(self, organization_id: str) -> None:
        self._delete_where("organization_id", organization_id)

    def _delete_where(self, key: str, value: str) -> None:
        # Nothing was ever indexed when the collection does not exist.
        if not self.client or not self.client.collection_exists(self.collection_name):
            return
        self.client.delete(
            collection_name=self.collection_name,
            points_selector=qdrant_models.FilterSelector(
                filter=qdrant_models.Filter(must=[_equals(key, value)])
            ),
        )

    def count_organization_chunks(self, organization_id: str) -> int:
        if not self.client or not self.client.collection_exists(self.collection_name):
            return 0
        return self.client.count(
            collection_name=self.collection_name,
            count_filter=qdrant_models.Filter(must=[_equals("organization_id", organization_id)]),
        ).count
