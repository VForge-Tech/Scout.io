from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field, field_validator

from app.core.webhooks import EVENTS


class WebhookCreate(BaseModel):
    url: str = Field(max_length=1024, pattern=r"^https?://[^\s/]+")
    events: str = "sync.completed"  # several are separated by commas

    @field_validator("events")
    @classmethod
    def known_events(cls, value: str) -> str:
        names = [name.strip() for name in value.split(",")]
        unknown = sorted(set(names) - set(EVENTS))
        if unknown:
            raise ValueError(f"Unknown events; choose from {', '.join(EVENTS)}")
        return ",".join(dict.fromkeys(names))


class WebhookRead(BaseModel):
    id: UUID
    organization_id: UUID
    url: str
    events: str
    is_active: bool
    created_at: datetime

    model_config = {"from_attributes": True}


class WebhookWithSecret(WebhookRead):
    secret: str  # shown here only


class DeliveryRead(BaseModel):
    id: UUID
    event_id: str
    event_type: str
    status: str
    attempts: int
    error: str | None
    created_at: datetime
    finished_at: datetime | None
