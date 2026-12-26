import logging
from datetime import datetime, timezone
from uuid import UUID

from celery import Celery

from app.core.config import get_settings
from app.core.metrics import register_celery_metrics

settings = get_settings()
register_celery_metrics()

celery_app = Celery(
    "scout",
    broker=settings.celery_broker_url,
    backend=settings.celery_result_backend,
    broker_connection_retry_on_startup=False,
)

celery_app.conf.broker_connection_timeout = 2
celery_app.conf.result_backend_timeout = 2

logger = logging.getLogger(__name__)


@celery_app.task(bind=True, max_retries=3, default_retry_delay=60)
def process_knowledge_source(self, source_id: str):
    from app.db.session import SessionLocal, bind_organization, bind_platform
    from app.models import KnowledgeSource
    from app.core.knowledge.embeddings import EmbeddingService
    from app.core.knowledge.engine import KnowledgeEngine
    from app.core.memory.knowledge_memory import KnowledgeMemory
    from app.core.memory.optimization_memory import OptimizationMemory
    from app.core.net import OutboundError

    db = SessionLocal()
    bind_platform(db)  # beat and broker messages carry no user
    try:
        source = db.query(KnowledgeSource).filter(
            KnowledgeSource.id == UUID(source_id)
        ).first()
        if not source:
            logger.error("Knowledge source %s not found", source_id)
            return {"status": "error", "message": "Source not found"}

        bind_organization(db, source.organization_id)
        source.sync_status = "processing"
        db.commit()

        chunks = _parse_and_chunk(source)

        engine = KnowledgeEngine(
            embedding_service=EmbeddingService(),
        )

        metadata = {
            "chatbot_id": str(source.chatbot_id) if source.chatbot_id else "",
            "source_type": source.source_type,
            "uri": source.uri,
        }

        # An empty result clears what an earlier sync had indexed.
        engine.replace_source(
            source.id, source.organization_id, [body for body, _ in chunks], metadata
        )

        # Answers cached before this sync may quote the old content.
        KnowledgeMemory().purge_org(str(source.organization_id))
        OptimizationMemory().invalidate_org_cache(str(source.organization_id))

        source.sync_status = "completed"
        source.last_sync_at = datetime.now(timezone.utc)
        db.commit()

        return {"status": "completed", "chunks": len(chunks)}

    except Exception as exc:
        logger.exception("Failed to process knowledge source %s", source_id)
        source = db.query(KnowledgeSource).filter(
            KnowledgeSource.id == UUID(source_id)
        ).first()
        if source:
            source.sync_status = "failed"
            db.commit()
        if isinstance(exc, OutboundError):  # a retry would end the same way
            return {"status": "failed", "message": str(exc)}
        raise self.retry(exc=exc)
    finally:
        db.close()


WEB_TYPES = {"url", "web", "website"}
FILE_TYPES = {"pdf", "docx", "markdown", "csv"}


def _parse_and_chunk(source) -> list[tuple[str, dict]]:
    """Read a source. Raises when it cannot be read; an empty list means it is empty."""
    from app.core.knowledge.connectors import ConnectorConfig, ConnectorRegistry
    from app.core.knowledge.documents import UPLOAD_PREFIX, html_to_text, read_upload
    from app.core.net import OutboundError, fetch

    options = source.config or {}
    connector_type = options.get("_connector_type")
    if connector_type:
        connector = ConnectorRegistry.get(connector_type)
        if connector is None:
            raise OutboundError(f"Unknown connector type {connector_type}")
        documents = connector().sync(
            ConnectorConfig(
                source_id=source.id,
                organization_id=source.organization_id,
                chatbot_id=source.chatbot_id,
                source_type=source.source_type,
                connector_type=connector_type,
                uri=source.uri,
                config=options,
            )
        )
        return [(chunk, meta) for body, meta in documents for chunk in _split(body)]

    if source.source_type in WEB_TYPES:
        page = fetch(source.uri)
        is_html = "html" in page.content_type
        content = html_to_text(page.text) if is_html else page.text
    elif source.uri.startswith(UPLOAD_PREFIX):
        content = read_upload(source.uri, source.organization_id)
    elif source.source_type in FILE_TYPES:
        raise OutboundError("Upload the file first and use the address uploading returns")
    else:
        content = source.uri  # the text itself
    return [(chunk, {}) for chunk in _split(content)]


def _split(content: str, size: int = 1000, overlap: int = 100) -> list[str]:
    """Pieces of ``size`` words. Each repeats the last ``overlap`` words of the one before."""
    words = content.split()
    if len(words) <= size:
        return [content.strip()] if words else []
    last_start = len(words) - overlap
    return [" ".join(words[i : i + size]) for i in range(0, last_start, size - overlap)]


@celery_app.task
def reindex_organization(organization_id: str):
    from app.db.session import SessionLocal, bind_platform
    from app.models import KnowledgeSource

    db = SessionLocal()
    bind_platform(db)  # beat and broker messages carry no user
    try:
        sources = db.query(KnowledgeSource).filter(
            KnowledgeSource.organization_id == UUID(organization_id)
        ).all()

        results = []
        for source in sources:
            result = process_knowledge_source.delay(str(source.id))
            results.append({"source_id": str(source.id), "task_id": result.id})

        return {"status": "dispatched", "tasks": results}
    finally:
        db.close()
