"""Schemas for Canned Response model."""
from pydantic import BaseModel
import uuid
from typing import Optional


class CannedResponseCreate(BaseModel):
    name: str
    category: str
    subject: str
    body: str


class CannedResponseUpdate(BaseModel):
    name: Optional[str] = None
    category: Optional[str] = None
    subject: Optional[str] = None
    body: Optional[str] = None
    is_active: Optional[bool] = None
    expected_version: int


class CannedResponseResponse(BaseModel):
    id: uuid.UUID
    tenant_id: uuid.UUID
    name: str
    category: str
    subject: str
    body: str
    is_active: bool
    created_at: str
    updated_at: str
    created_by: Optional[uuid.UUID]

    class Config:
        from_attributes = True
