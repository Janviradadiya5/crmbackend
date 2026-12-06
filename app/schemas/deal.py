from pydantic import BaseModel, ConfigDict, Field
from datetime import date, datetime
import uuid
from typing import Literal

DEAL_STAGES = Literal["New", "Contacted", "Qualified", "Proposal", "Negotiation", "Won", "Lost"]
LOST_REASONS = Literal["Price", "Competitor", "No Budget", "Timing", "Lost Interest", "Other"]

class DealCreate(BaseModel):
    name: str
    amount: float = Field(..., ge=0.0)
    stage: DEAL_STAGES
    probability: int = Field(0, ge=0, le=100)
    expected_close_date: date | None = None
    company_id: uuid.UUID | None = None
    customer_id: uuid.UUID | None = None
    owner_id: uuid.UUID | None = None
    lost_reason: LOST_REASONS | None = None

class DealUpdate(BaseModel):
    name: str | None = None
    amount: float | None = Field(None, ge=0.0)
    stage: DEAL_STAGES | None = None
    probability: int | None = Field(None, ge=0, le=100)
    expected_close_date: date | None = None
    actual_close_date: date | None = None
    customer_id: uuid.UUID | None = None
    company_id: uuid.UUID | None = None
    owner_id: uuid.UUID | None = None
    lost_reason: LOST_REASONS | None = None

class DealResponse(BaseModel):
    id: uuid.UUID
    name: str
    amount: float
    stage: str
    probability: int
    expected_close_date: date | None
    actual_close_date: date | None
    customer_id: uuid.UUID | None
    company_id: uuid.UUID | None
    owner_id: uuid.UUID | None
    lost_reason: str | None
    stage_changed_at: datetime | None
    tenant_id: uuid.UUID
    version: int

    model_config = ConfigDict(from_attributes=True)

class DealListResponse(BaseModel):
    items: list[DealResponse]
    total: int
    skip: int
    limit: int
