import uuid

from sqlalchemy import JSON, Column, DateTime, ForeignKey, Index, String, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import relationship

from app.db.base import Base

JsonType = JSON().with_variant(JSONB, "postgresql")


class KnowledgeSource(Base):
    __tablename__ = "knowledge_sources"
    __table_args__ = (
        Index("ix_knowledge_sources_organization_id_created_at_id", "organization_id", "created_at", "id"),
        Index("ix_knowledge_sources_chatbot_id_created_at_id", "chatbot_id", "created_at", "id"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organization_id = Column(
        UUID(as_uuid=True), ForeignKey("organizations.id"), nullable=False
    )
    chatbot_id = Column(
        UUID(as_uuid=True), ForeignKey("chatbots.id"), nullable=True
    )
    source_type = Column(String(50), nullable=False)
    uri = Column(String, nullable=False)
    config = Column(JsonType, default=dict, server_default="{}")
    sync_status = Column(String(50), default="pending")
    sync_error = Column(String(500), nullable=True)  # shown to the organization
    last_sync_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    deletion_id = Column(UUID(as_uuid=True), nullable=True)  # set: hidden, see core/trash.py

    organization = relationship("Organization")
    chatbot = relationship("Chatbot", back_populates="knowledge_sources")
