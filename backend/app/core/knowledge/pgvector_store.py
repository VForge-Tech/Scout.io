"""Vector store on PostgreSQL with pgvector, protected by row-level security."""

import logging
import re

from sqlalchemy import text
from sqlalchemy.engine import Connection

from app.core.ai.errors import AIBudgetError
from app.core.config import get_settings
from app.core.knowledge.embeddings import EmbeddingService
from app.core.metrics import KEYWORD_RETRIEVALS
from app.db.session import engine, org_session, platform_session

settings = get_settings()
logger = logging.getLogger(__name__)

TABLE_LOCK = 7262025002


def _literal(vector: list[float]) -> str:
    return "[" + ",".join(repr(float(x)) for x in vector) + "]"


def create_vector_table(connection: Connection, dimension: int) -> None:
    """Create the table and its policies. The role must be able to create tables."""
    dimension = int(dimension)
    if dimension <= 0:
        raise ValueError("embedding_dimension must be a positive integer")
    connection.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": TABLE_LOCK})
    if not connection.execute(
        text("SELECT 1 FROM pg_extension WHERE extname = 'vector'")
    ).scalar():
        connection.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
    # DDL takes no bind parameters; dimension is an int by now.
    connection.execute(
        text(
            f"""
            CREATE TABLE IF NOT EXISTS knowledge_vectors (
                id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                source_id TEXT NOT NULL,
                organization_id TEXT NOT NULL,
                chatbot_id TEXT DEFAULT '',
                text TEXT NOT NULL,
                chunk_index INT DEFAULT 0,
                embedding vector({dimension}),
                created_at TIMESTAMPTZ DEFAULT NOW()
            )
            """
        )
    )
    for statement in (
        "CREATE INDEX IF NOT EXISTS ix_knowledge_vectors_org_chatbot "
        "ON knowledge_vectors (organization_id, chatbot_id)",
        "CREATE INDEX IF NOT EXISTS ix_knowledge_vectors_source ON knowledge_vectors (source_id)",
        "ALTER TABLE knowledge_vectors ENABLE ROW LEVEL SECURITY",
        "ALTER TABLE knowledge_vectors FORCE ROW LEVEL SECURITY",
        "DROP POLICY IF EXISTS org_isolation_policy ON knowledge_vectors",
        "CREATE POLICY org_isolation_policy ON knowledge_vectors FOR ALL "
        "USING (organization_id = NULLIF(current_setting('app.current_org_id', true), '')) "
        "WITH CHECK (organization_id = NULLIF(current_setting('app.current_org_id', true), ''))",
        "DROP POLICY IF EXISTS platform_admin_bypass ON knowledge_vectors",
        "CREATE POLICY platform_admin_bypass ON knowledge_vectors FOR ALL "
        "USING (current_setting('app.is_platform_admin', true) = 'true') "
        "WITH CHECK (current_setting('app.is_platform_admin', true) = 'true')",
    ):
        connection.execute(text(statement))


class PGVectorStore:
    degraded = False

    def __init__(self, embedding_service: EmbeddingService | None = None):
        self.embedding_service = embedding_service or EmbeddingService()

    def ensure_collection(self) -> None:
        """Create the table if the migration step has not. Needs an owner role."""
        with platform_session() as db:
            if db.execute(text("SELECT to_regclass('knowledge_vectors')")).scalar():
                return
        with engine.begin() as connection:
            create_vector_table(connection, settings.embedding_dimension)

    def replace_source(
        self,
        source_id: str,
        organization_id: str,
        chunks: list[tuple[str, str, dict]],
    ) -> None:
        """Make the store hold exactly these ``(id, text, metadata)`` chunks for a source."""
        self.ensure_collection()
        with org_session(organization_id) as db:
            known = {
                str(row[0])
                for row in db.execute(
                    text("SELECT id FROM knowledge_vectors WHERE source_id = :sid"),
                    {"sid": source_id},
                )
            }
        new = [chunk for chunk in chunks if chunk[0] not in known]
        vectors = self.embedding_service.embed_texts([c[1] for c in new], organization_id) if new else []
        ids = [chunk[0] for chunk in chunks]

        with org_session(organization_id) as db:
            for (chunk_id, body, metadata), vector in zip(new, vectors, strict=True):
                db.execute(
                    text(
                        """
                        INSERT INTO knowledge_vectors
                            (id, source_id, organization_id, chatbot_id, text,
                             chunk_index, embedding)
                        VALUES (CAST(:id AS uuid), :source_id, :org_id, :chatbot_id, :text,
                                :chunk_index, CAST(:embedding AS vector))
                        ON CONFLICT (id) DO UPDATE SET
                            text = EXCLUDED.text,
                            chatbot_id = EXCLUDED.chatbot_id,
                            chunk_index = EXCLUDED.chunk_index,
                            embedding = EXCLUDED.embedding
                        """
                    ),
                    {
                        "id": chunk_id,
                        "source_id": source_id,
                        "org_id": organization_id,
                        "chatbot_id": str(metadata.get("chatbot_id") or ""),
                        "text": body,
                        "chunk_index": metadata.get("chunk_index", 0),
                        "embedding": _literal(vector),
                    },
                )
            for chunk_id, _body, metadata in chunks:
                if chunk_id in known:
                    db.execute(
                        text(
                            "UPDATE knowledge_vectors SET chunk_index = :i, chatbot_id = :bot "
                            "WHERE id = CAST(:id AS uuid)"
                        ),
                        {
                            "i": metadata.get("chunk_index", 0),
                            "bot": str(metadata.get("chatbot_id") or ""),
                            "id": chunk_id,
                        },
                    )
            db.execute(
                text(
                    "DELETE FROM knowledge_vectors "
                    "WHERE source_id = :sid AND NOT (id = ANY(CAST(:ids AS uuid[])))"
                ),
                {"sid": source_id, "ids": ids},
            )
            db.commit()

    def search(
        self,
        query: str,
        top_k: int = 5,
        organization_id: str | None = None,
        chatbot_id: str | None = None,
    ) -> list[dict]:
        if not organization_id:
            raise ValueError("organization_id is required")
        condition = "organization_id = :org_id"
        params = {"limit": top_k, "org_id": organization_id}
        if chatbot_id:
            condition += " AND chatbot_id = :chatbot_id"
            params["chatbot_id"] = chatbot_id

        self.degraded = False
        try:
            params["wanted"] = _literal(
                self.embedding_service.embed_query(query, organization_id)
            )
            score = "1 - (embedding <=> CAST(:wanted AS vector))"
            order = "embedding <=> CAST(:wanted AS vector)"
        except AIBudgetError:
            raise
        except Exception as exc:
            logger.error("No vector for the question, using keyword match: %s", exc)
            self.degraded = True
            KEYWORD_RETRIEVALS.inc()
            params["wanted"] = " | ".join(sorted(set(re.findall(r"\w+", query.lower()))))
            words = "to_tsvector('english', text)"
            score = f"ts_rank({words}, to_tsquery('english', :wanted))"
            condition += f" AND {words} @@ to_tsquery('english', :wanted)"
            order = "score DESC"

        with org_session(organization_id) as db:
            rows = db.execute(
                text(
                    f"""
                    SELECT id, text, source_id, chunk_index, {score} AS score
                    FROM knowledge_vectors
                    WHERE {condition}
                    ORDER BY {order}
                    LIMIT :limit
                    """
                ),
                params,
            ).fetchall()
        return [
            {
                "id": str(row.id),
                "score": float(row.score) if row.score is not None else 0.0,
                "text": row.text,
                "source_id": row.source_id,
                "chunk_index": row.chunk_index,
                "metadata": {},
            }
            for row in rows
        ]

    def delete_source_chunks(self, source_id: str) -> None:
        self._delete("source_id", source_id)

    def delete_organization_chunks(self, organization_id: str) -> None:
        self._delete("organization_id", organization_id)

    def _delete(self, column: str, value: str) -> None:
        with platform_session() as db:
            if not db.execute(text("SELECT to_regclass('knowledge_vectors')")).scalar():
                return
            db.execute(text(f"DELETE FROM knowledge_vectors WHERE {column} = :v"), {"v": value})
            db.commit()

    def count_organization_chunks(self, organization_id: str) -> int:
        with platform_session() as db:
            if not db.execute(text("SELECT to_regclass('knowledge_vectors')")).scalar():
                return 0
            return (
                db.execute(
                    text("SELECT COUNT(*) FROM knowledge_vectors WHERE organization_id = :oid"),
                    {"oid": organization_id},
                ).scalar()
                or 0
            )
