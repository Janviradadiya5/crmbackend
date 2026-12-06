from pydantic import BaseModel, ConfigDict
from datetime import datetime
import uuid
from typing import Literal


AUTOMATION_STATUSES = Literal["pending", "running", "success", "failed", "partial"]


class AutomationHistoryResponse(BaseModel):
    id: uuid.UUID
    rule_id: uuid.UUID
    trigger_event: str
    trigger_payload: dict
    status: str
    logs: list
    execution_time_ms: int
    tenant_id: uuid.UUID
    created_at: datetime
    version: int

    model_config = ConfigDict(from_attributes=True)


class AutomationHistoryListResponse(BaseModel):
    items: list[AutomationHistoryResponse]
    total: int
    skip: int
    limit: int
