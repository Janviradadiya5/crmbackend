from pydantic import BaseModel, ConfigDict, Field
from datetime import datetime
from typing import Any
import uuid


class AutomationRuleCreate(BaseModel):
    name: str = Field(..., min_length=1)
    trigger_event: str = Field(..., description="e.g. lead_created, deal_stage_changed, invoice_sent")
    conditions: dict[str, Any] = Field(default_factory=dict, description="Conditions to match trigger payload")
    actions: list[dict[str, Any]] = Field(..., min_length=1, description="List of action objects")
    is_active: bool = True


class AutomationRuleUpdate(BaseModel):
    name: str | None = None
    conditions: dict[str, Any] | None = None
    actions: list[dict[str, Any]] | None = None
    is_active: bool | None = None
    expected_version: int


class AutomationRuleResponse(BaseModel):
    id: uuid.UUID
    tenant_id: uuid.UUID
    name: str
    trigger_event: str
    conditions: dict[str, Any]
    actions: list[dict[str, Any]]
    is_active: bool
    created_at: datetime
    updated_at: datetime
    version: int

    model_config = ConfigDict(from_attributes=True)


class AutomationRuleListResponse(BaseModel):
    items: list[AutomationRuleResponse]
    total: int
    skip: int
    limit: int


class DeadLetterJobResponse(BaseModel):
    id: uuid.UUID
    tenant_id: uuid.UUID
    job_name: str
    payload: dict[str, Any]
    error_message: str
    retry_count: int
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class DeadLetterJobListResponse(BaseModel):
    items: list[DeadLetterJobResponse]
    total: int
    skip: int
    limit: int
