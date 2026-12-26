import uuid

from sqlalchemy import JSON, Column, DateTime, ForeignKey, Index, Integer, String, Text, func, text
from sqlalchemy.dialects.postgresql import JSONB, UUID

from app.db.base import Base

JsonType = JSON().with_variant(JSONB, "postgresql")
UNFINISHED = text("finished_at IS NULL")


class BackgroundJob(Base):
    """One piece of background work. Written and read through ``app.core.jobs``."""

    __tablename__ = "background_jobs"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    # Empty for work that belongs to the platform.
    organization_id = Column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=True
    )
    kind = Column(String(50), nullable=False)
    # What it is about, for example the source or the webhook.
    subject_id = Column(UUID(as_uuid=True), nullable=True)
    payload = Column(JsonType, nullable=False)
    # No second unfinished job may have the same one.
    unique_key = Column(String(200), nullable=True)
    status = Column(String(10), nullable=False)  # queued, sent, running, done, dead
    attempts = Column(Integer, nullable=False)
    # queued: when to publish. sent: when to assume the message is lost.
    # running: when to assume the worker is lost.
    due_at = Column(DateTime(timezone=True), nullable=False)
    lease = Column(UUID(as_uuid=True), nullable=True)
    error = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    finished_at = Column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        Index(
            "ix_background_jobs_due", "due_at",
            postgresql_where=UNFINISHED, sqlite_where=UNFINISHED,
        ),
        Index(
            "uq_background_jobs_unfinished", "unique_key", unique=True,
            postgresql_where=UNFINISHED, sqlite_where=UNFINISHED,
        ),
        Index("ix_background_jobs_finished_at", "finished_at"),
        Index("ix_background_jobs_organization_id", "organization_id"),
        Index("ix_background_jobs_subject_id_created_at_id", "subject_id", "created_at", "id"),
    )
