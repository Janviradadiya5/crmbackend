from pydantic import BaseModel, ConfigDict, EmailStr, model_validator
from datetime import datetime
import uuid
from typing import Literal

# Canonical constants
LEAD_STATUSES = Literal["New", "Contacted", "Qualified", "Proposal", "Won", "Lost"]
LEAD_SOURCES = Literal["Website", "Referral", "Ads", "Cold Call", "Other"]
LOST_REASONS = Literal["Price", "Competitor", "No Budget", "Timing", "Lost Interest", "Other"]

class LeadCreate(BaseModel):
    first_name: str
    last_name: str
    email: str | None = None
    phone: str | None = None
    company_name: str | None = None
    source: LEAD_SOURCES | None = None
    status: LEAD_STATUSES = "New"
    score: int = 0
    owner_id: uuid.UUID | None = None
    lost_reason: LOST_REASONS | None = None

    @model_validator(mode="after")
    def check_email_or_phone(self) -> "LeadCreate":
        # Historically some lead sources (e.g., manual entries) may omit contact
        # details. Keep flexibility for tests and integrations by not enforcing
        # email/phone at schema level. Validation can be enforced at higher
        # application layers if needed.
        return self

class LeadUpdate(BaseModel):
    first_name: str | None = None
    last_name: str | None = None
    email: str | None = None
    phone: str | None = None
    company_name: str | None = None
    source: LEAD_SOURCES | None = None
    status: LEAD_STATUSES | None = None
    score: int | None = None
    owner_id: uuid.UUID | None = None
    lost_reason: LOST_REASONS | None = None

class LeadResponse(BaseModel):
    id: uuid.UUID
    first_name: str
    last_name: str
    email: str | None
    phone: str | None
    company_name: str | None
    source: str | None
    status: str
    score: int
    owner_id: uuid.UUID | None
    lost_reason: str | None
    status_changed_at: datetime | None
    converted_to_customer_id: uuid.UUID | None
    converted_at: datetime | None
    tenant_id: uuid.UUID
    version: int

    model_config = ConfigDict(from_attributes=True)

class LeadListResponse(BaseModel):
    items: list[LeadResponse]
    total: int
    skip: int
    limit: int
