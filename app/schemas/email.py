import uuid
from typing import Optional
from pydantic import BaseModel, ConfigDict
from datetime import datetime


class EmailTemplateBase(BaseModel):
    name: str
    subject: str
    body_html: str


class EmailTemplateCreate(EmailTemplateBase):
    pass


class EmailTemplateUpdate(BaseModel):
    """All fields optional for partial update."""
    name: str | None = None
    subject: str | None = None
    body_html: str | None = None


class EmailTemplateResponse(EmailTemplateBase):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    tenant_id: uuid.UUID
    version: int
    created_at: datetime
    updated_at: datetime


class EmailAccountResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    provider: str
    email_address: str
    is_active: bool
    is_primary: bool
    created_at: datetime


class SendEmailRequest(BaseModel):
    to_email: str
    subject: str
    body_html: Optional[str] = None
    template_id: Optional[uuid.UUID] = None
    template_vars: Optional[dict] = None
    related_to_type: Optional[str] = None
    related_to_id: Optional[uuid.UUID] = None
    # Optional: attach existing attachments by ID
    attachment_ids: Optional[list[uuid.UUID]] = None
    # Optional: ask server to generate related PDF (e.g., quotation) and attach
    include_generated_pdf: Optional[bool] = False
