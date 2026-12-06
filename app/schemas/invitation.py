from pydantic import BaseModel, ConfigDict, EmailStr
from datetime import datetime
import uuid
from typing import Literal
from app.models.invitation import InvitationStatus


INVITATION_STATUSES = Literal["pending", "accepted", "expired", "revoked"]


class InvitationCreate(BaseModel):
    email: EmailStr
    role_id: uuid.UUID
    expires_in_days: int = 7  # Default 7 days


class InvitationResponse(BaseModel):
    id: uuid.UUID
    email: str
    role_id: uuid.UUID
    role_name: str | None = None
    token: str
    status: str
    expires_at: datetime
    accepted_at: datetime | None
    invited_by: uuid.UUID | None
    invited_by_name: str | None = None
    accepted_by: uuid.UUID | None
    tenant_id: uuid.UUID
    created_at: datetime
    version: int

    model_config = ConfigDict(from_attributes=True)


class InvitationListResponse(BaseModel):
    items: list[InvitationResponse]
    total: int
    skip: int
    limit: int


class InvitationAccept(BaseModel):
    token: str
    password: str
    first_name: str
    last_name: str


class InvitationResend(BaseModel):
    invitation_id: uuid.UUID
