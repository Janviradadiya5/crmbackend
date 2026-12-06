from pydantic import BaseModel, ConfigDict, Field
from datetime import datetime
import uuid
from typing import Literal

TASK_PRIORITIES = Literal["Low", "Medium", "High", "Urgent"]
TASK_STATUSES = Literal["Pending", "In Progress", "Completed"]
TASK_RELATED_TYPES = Literal["Lead", "Customer", "Deal", "Ticket"]

class TaskCreate(BaseModel):
    title: str
    description: str | None = None
    due_date: datetime | None = None
    priority: TASK_PRIORITIES = "Medium"
    status: TASK_STATUSES = "Pending"
    assigned_to: uuid.UUID | None = None
    related_to_type: TASK_RELATED_TYPES | None = None
    related_to_id: uuid.UUID | None = None
    parent_task_id: uuid.UUID | None = None
    recurrence_rule: str | None = None

class TaskUpdate(BaseModel):
    title: str | None = None
    description: str | None = None
    due_date: datetime | None = None
    priority: TASK_PRIORITIES | None = None
    status: TASK_STATUSES | None = None
    assigned_to: uuid.UUID | None = None
    related_to_type: TASK_RELATED_TYPES | None = None
    related_to_id: uuid.UUID | None = None
    parent_task_id: uuid.UUID | None = None
    recurrence_rule: str | None = None

class TaskResponse(BaseModel):
    id: uuid.UUID
    title: str
    description: str | None
    due_date: datetime | None
    priority: str
    status: str
    assigned_to: uuid.UUID | None
    related_to_type: str | None
    related_to_id: uuid.UUID | None
    parent_task_id: uuid.UUID | None
    recurrence_rule: str | None
    tenant_id: uuid.UUID
    version: int

    model_config = ConfigDict(from_attributes=True)

class TaskListResponse(BaseModel):
    items: list[TaskResponse]
    total: int
    skip: int
    limit: int
