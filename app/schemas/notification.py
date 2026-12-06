import uuid
from datetime import datetime
from pydantic import BaseModel, ConfigDict


class NotificationResponse(BaseModel):
    id: uuid.UUID
    tenant_id: uuid.UUID
    user_id: uuid.UUID
    type: str
    message: str
    is_read: bool
    action_url: str | None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)
