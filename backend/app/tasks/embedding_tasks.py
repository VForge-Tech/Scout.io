"""Reading a knowledge source and putting it in the search index."""

import logging
from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy.orm import Session

from app.celery_app import celery_app
from app.core import jobs
from app.core.net import OutboundError
from app.core.webhooks import emit
from app.db.session import bind_organization, platform_session, release_connection
from app.models import BackgroundJob, KnowledgeSource

logger = logging.getLogger(__name__)

SYNC = "source.sync"
UNREADABLE = "The source could not be processed. Try again, or contact support if it keeps failing."


def request_sync(db: Session, source: KnowledgeSource) -> UUID | None:
    """Queue a sync in the caller's transaction. None when one is waiting or running."""
    job_id = jobs.enqueue(
        db,
        SYNC,
        {},
        organization_id=source.organization_id,
        subject_id=source.id,
        unique_key=f"{SYNC}:{source.id}",
    )
    if job_id:
        source.sync_status, source.sync_error = "pending", None
    return job_id


def sync_source(db: Session, source_id: UUID) -> int:
    """Index one source and return the number of chunks. The caller commits the end."""
    from app.core.knowledge.embeddings import EmbeddingService
    from app.core.knowledge.engine import KnowledgeEngine
    from app.core.memory.knowledge_memory import KnowledgeMemory
    from app.core.memory.optimization_memory import OptimizationMemory

    source = db.get(KnowledgeSource, source_id)
    if source is None:  # deleted since
        return 0
    source.sync_status, source.sync_error = "processing", None
    db.commit()
    db.refresh(source)
    release_connection(db, source)

    chunks = _parse_and_chunk(source)
    engine = KnowledgeEngine(embedding_service=EmbeddingService())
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

    current = db.get(KnowledgeSource, source_id, with_for_update=True)
    if current is None:  # deleted meanwhile: do not leave its text in the index
        engine.delete_source_data(str(source_id))
        return 0
    current.sync_status = "completed"
    current.last_sync_at = datetime.now(timezone.utc)
    emit(
        db,
        current.organization_id,
        "sync.completed",
        {
            "source_id": str(source_id),
            "chatbot_id": metadata["chatbot_id"] or None,
            "chunks": len(chunks),
        },
    )
    return len(chunks)


def _sync_failed(db: Session, source_id: UUID, exc: Exception, final: bool) -> None:
    source = db.get(KnowledgeSource, source_id)
    if source is None:
        return
    # Only these messages are written for the organization to read.
    source.sync_error = str(exc)[:500] if isinstance(exc, OutboundError) else UNREADABLE
    source.sync_status = "failed" if final else "pending"
    if final:
        emit(
            db,
            source.organization_id,
            "sync.failed",
            {
                "source_id": str(source_id),
                "chatbot_id": str(source.chatbot_id) if source.chatbot_id else None,
                "error": source.sync_error,
            },
        )


@jobs.job(
    SYNC,
    "ingestion",
    permanent=(OutboundError,),
    on_failure=lambda db, job, exc, final: _sync_failed(db, job.subject_id, exc, final),
    one_tenant_limited=True,
)
def _sync_job(db: Session, job: BackgroundJob) -> None:
    sync_source(db, job.subject_id)


@celery_app.task
def process_knowledge_source(source_id: str):
    """Sync at once, without a job: for the seed scripts, and for messages the
    previous release left in the queue."""
    with platform_session() as db:
        source = db.get(KnowledgeSource, UUID(source_id))
        if source is None:
            logger.error("Knowledge source %s not found", source_id)
            return {"status": "error", "message": "Source not found"}
        bind_organization(db, source.organization_id)
        try:
            chunks = sync_source(db, UUID(source_id))
            db.commit()
            return {"status": "completed", "chunks": chunks}
        except Exception as exc:
            logger.exception("Failed to process knowledge source %s", source_id)
            db.rollback()
            _sync_failed(db, UUID(source_id), exc, final=True)
            db.commit()
            if isinstance(exc, OutboundError):
                return {"status": "failed", "message": str(exc)}
            raise


WEB_TYPES = {"url", "web", "website"}
FILE_TYPES = {"pdf", "docx", "markdown", "csv"}


def _parse_and_chunk(source) -> list[tuple[str, dict]]:
    """Read a source. Raises when it cannot be read; an empty list means it is empty."""
    from app.core.knowledge.connectors import ConnectorConfig, ConnectorRegistry
    from app.core.knowledge.documents import UPLOAD_PREFIX, html_to_text, read_upload
    from app.core.net import fetch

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
    """Queue a sync of every source that has none waiting."""
    with platform_session() as db:
        bind_organization(db, organization_id)
        queued = [
            job_id
            for source in db.query(KnowledgeSource).filter(
                KnowledgeSource.organization_id == UUID(organization_id)
            )
            if (job_id := request_sync(db, source))
        ]
        db.commit()
        return {"status": "queued", "jobs": [str(job_id) for job_id in queued]}
