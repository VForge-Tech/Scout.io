from uuid import UUID

from pydantic import BaseModel, Field


class WidgetSessionCreate(BaseModel):
    chatbot_id: UUID
    customer_id: str | None = Field(default=None, max_length=255)
    metadata: dict = {}


class WidgetSessionResponse(BaseModel):
    session_id: str
    token: str


class WidgetMessageRequest(BaseModel):
    # The token already names the session. Accepted for older clients, and
    # refused when it names a different one.
    session_id: UUID | None = None
    content: str = Field(min_length=1, max_length=4000)
    metadata: dict = {}


class WidgetMessageResponse(BaseModel):
    reply: str
    session_id: str
