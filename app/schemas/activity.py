import uuid
from datetime import datetime
from typing import Any, Literal
from pydantic import BaseModel, ConfigDict

ACTIVITY_TYPES = Literal["Call", "Email", "Meeting", "Note", "StatusChange", "TaskCreated", "System"]
ACTIVITY_RELATED_TYPES = Literal["Lead", "Customer", "Deal", "Ticket", "Company", "Contact"]


class ActivityCreate(BaseModel):
    type: ACTIVITY_TYPES
    description: str | None = None
    related_to_type: ACTIVITY_RELATED_TYPES
    related_to_id: uuid.UUID
    metadata_: dict[str, Any] | None = None


class ActivityResponse(BaseModel):
    id: uuid.UUID
    tenant_id: uuid.UUID
    type: str
    description: str | None
    related_to_type: str
    related_to_id: uuid.UUID
    performed_by: uuid.UUID
    metadata_: dict[str, Any] | None = None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)
