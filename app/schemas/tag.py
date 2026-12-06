from pydantic import BaseModel, ConfigDict
from datetime import datetime
import uuid

class TagCreate(BaseModel):
    name: str
    color: str | None = None
    description: str | None = None

class TagUpdate(BaseModel):
    name: str | None = None
    color: str | None = None
    description: str | None = None

class TagResponse(BaseModel):
    id: uuid.UUID
    name: str
    color: str | None
    description: str | None
    tenant_id: uuid.UUID
    version: int

    model_config = ConfigDict(from_attributes=True)

class TagListResponse(BaseModel):
    items: list[TagResponse]
    total: int
    skip: int
    limit: int


class CustomerTagCreate(BaseModel):
    customer_id: uuid.UUID
    tag_id: uuid.UUID

class CustomerTagResponse(BaseModel):
    id: uuid.UUID
    customer_id: uuid.UUID
    tag_id: uuid.UUID
    tenant_id: uuid.UUID
    version: int

    model_config = ConfigDict(from_attributes=True)
