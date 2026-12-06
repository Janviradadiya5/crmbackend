from pydantic import BaseModel, ConfigDict, Field
from datetime import datetime
from typing import Literal
import uuid

TICKET_STATUSES = Literal["Open", "In Progress", "Waiting Customer", "Resolved", "Closed"]
TICKET_PRIORITIES = Literal["Low", "Medium", "High", "Urgent"]


class TicketCreate(BaseModel):
    customer_id: uuid.UUID | None = None
    subject: str = Field(..., min_length=1)
    description: str = Field(..., min_length=1)
    priority: TICKET_PRIORITIES = "Low"
    status: TICKET_STATUSES = "Open"
    assigned_to: uuid.UUID | None = None
    sla_due_date: datetime | None = None


class TicketUpdate(BaseModel):
    status: TICKET_STATUSES | None = None
    priority: TICKET_PRIORITIES | None = None
    assigned_to: uuid.UUID | None = None
    sla_due_date: datetime | None = None
    sla_breached: bool | None = None
    expected_version: int


class TicketReplyCreate(BaseModel):
    reply_text: str = Field(..., min_length=1)
    is_internal_note: bool = False


class TicketReplyResponse(BaseModel):
    id: uuid.UUID
    ticket_id: uuid.UUID
    reply_text: str
    is_internal_note: bool
    author_id: uuid.UUID
    tenant_id: uuid.UUID
    created_at: datetime
    version: int

    model_config = ConfigDict(from_attributes=True)


class TicketResponse(BaseModel):
    id: uuid.UUID
    ticket_number: str
    customer_id: uuid.UUID
    subject: str
    description: str
    status: str
    priority: str
    assigned_to: uuid.UUID | None
    resolution_time_minutes: int | None
    sla_due_date: datetime | None
    sla_breached: bool
    tenant_id: uuid.UUID
    created_at: datetime
    updated_at: datetime
    version: int
    replies: list[TicketReplyResponse] = []

    model_config = ConfigDict(from_attributes=True)


class TicketListResponse(BaseModel):
    items: list[TicketResponse]
    total: int
    skip: int
    limit: int
