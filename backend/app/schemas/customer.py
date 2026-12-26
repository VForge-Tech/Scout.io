from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field


class CustomerRequest(BaseModel):
    customer_id: str = Field(min_length=1, max_length=255)


class ExportedMessage(BaseModel):
    role: str
    content: str
    created_at: datetime
    attachments: list
    metadata: dict


class ExportedConversation(BaseModel):
    id: UUID
    chatbot_id: UUID
    started_at: datetime
    ended_at: datetime | None
    metadata: dict
    messages: list[ExportedMessage]


class CustomerExport(BaseModel):
    customer_id: str
    conversations: list[ExportedConversation]


class CustomerDeleted(BaseModel):
    conversations: int
    messages: int
