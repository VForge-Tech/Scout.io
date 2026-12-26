from datetime import datetime
from uuid import UUID

from pydantic import BaseModel


class OrganizationRead(BaseModel):
    id: UUID
    name: str
    configuration: dict
    plan: str
    plan_status: str
    razorpay_customer_id: str | None = None
    razorpay_subscription_id: str | None = None
    suspended_at: datetime | None = None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class OrganizationUpdate(BaseModel):
    name: str | None = None
    configuration: dict | None = None


class MemberRead(BaseModel):
    id: UUID
    email: str
    full_name: str
    role: str
    is_active: bool
    mfa_enabled: bool
    created_at: datetime

    model_config = {"from_attributes": True}
