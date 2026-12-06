import uuid
from datetime import datetime
from pydantic import BaseModel, ConfigDict


class AttachmentCreate(BaseModel):
    file_name: str
    file_size: int | None = None
    mime_type: str | None = None
    storage_path: str
    related_to_type: str
    related_to_id: uuid.UUID


class AttachmentResponse(BaseModel):
    id: uuid.UUID
    tenant_id: uuid.UUID
    file_name: str
    file_size: int | None
    mime_type: str | None
    storage_path: str
    related_to_type: str
    related_to_id: uuid.UUID
    created_by: uuid.UUID | None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)
