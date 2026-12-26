from sqlalchemy import Column, ForeignKey, Integer, String
from sqlalchemy.dialects.postgresql import UUID

from app.db.base import Base


class MessageCount(Base):
    """Messages an organization stored in a month, kept for the plan's quota.

    Written only through ``app.core.billing.limits``.
    """

    __tablename__ = "message_counts"

    organization_id = Column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), primary_key=True
    )
    period = Column(String(7), primary_key=True)  # "YYYY-MM", UTC
    messages = Column(Integer, nullable=False)
