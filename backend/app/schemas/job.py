from datetime import datetime
from uuid import UUID

from pydantic import BaseModel


class JobRead(BaseModel):
    id: UUID
    organization_id: UUID | None
    kind: str
    subject_id: UUID | None
    status: str
    attempts: int
    error: str | None
    due_at: datetime
    created_at: datetime
    finished_at: datetime | None

    model_config = {"from_attributes": True}
