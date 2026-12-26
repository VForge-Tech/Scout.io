from sqlalchemy import JSON, Column, DateTime, ForeignKey, Integer, String, func
from sqlalchemy.dialects.postgresql import JSONB, UUID

from app.db.base import Base

JsonType = JSON().with_variant(JSONB, "postgresql")


class IdempotencyKey(Base):
    """The answer to a request that carried an ``Idempotency-Key``."""

    __tablename__ = "idempotency_keys"

    organization_id = Column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), primary_key=True
    )
    key = Column(String(255), primary_key=True)
    request_hash = Column(String(64), nullable=False)
    status_code = Column(Integer, nullable=True)
    response = Column(JsonType, nullable=True)
    created_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False, index=True
    )


class InboundEvent(Base):
    """An event another service sent, kept so that a repeat changes nothing."""

    __tablename__ = "inbound_events"

    provider = Column(String(30), primary_key=True)
    event_id = Column(String(100), primary_key=True)
    organization_id = Column(
        UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    received_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False, index=True
    )
