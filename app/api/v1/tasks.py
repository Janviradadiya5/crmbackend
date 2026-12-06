from app.core.responses import ok, paginated, ApiResponse, ApiListResponse
from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession
import uuid

from app.db.session import get_db
from app.api.dependencies.auth import (
    get_current_user_id,
    get_current_tenant_id,
    RoleChecker,
)
from app.schemas.task import (
    TaskCreate, TaskUpdate, TaskResponse, TaskListResponse,
    TASK_STATUSES, TASK_RELATED_TYPES,
)
from app.services import task_service

router = APIRouter(prefix="/tasks", tags=["Tasks Management"])

_read  = Depends(RoleChecker(["tasks:read"]))
_write = Depends(RoleChecker(["tasks:write"]))
_del   = Depends(RoleChecker(["tasks:delete"]))


@router.get("/")
async def list_tasks(
    assigned_to: uuid.UUID | None = Query(None, description="Filter by user assigned"),
    status: TASK_STATUSES | None = Query(None, description="Filter by status"),
    priority: str | None = Query(None, description="Filter by priority"),
    related_to_type: TASK_RELATED_TYPES | None = Query(None, description="Lead | Customer | Deal | Ticket"),
    related_to_id: uuid.UUID | None = Query(None),
    search: str | None = Query(None, description="Search by title"),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    _: None = _read,
):
    """List all tasks. Filterable by assignee, status, priority, linked entity, and search."""
    items, total = await task_service.list_tasks(
        db,
        tenant_id=tenant_id,
        skip=skip,
        limit=limit,
        assigned_to=assigned_to,
        status=status,
        priority=priority,
        related_to_type=related_to_type,
        related_to_id=related_to_id,
        search=search,
    )
    return paginated([TaskResponse.model_validate(t) for t in items], total=total, skip=skip, limit=limit)


@router.post("/", response_model=ApiResponse[TaskResponse], status_code=status.HTTP_201_CREATED)
async def create_task(
    payload: TaskCreate,
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    user_id: uuid.UUID = Depends(get_current_user_id),
    _: None = _write,
):
    """Create a new task optionally linked to a Lead, Customer, Deal, or Ticket."""
    task = await task_service.create_task(
        db, data=payload, tenant_id=tenant_id, created_by=user_id
    )
    return ok(TaskResponse.model_validate(task).model_dump())


@router.get("/{task_id}", response_model=ApiResponse[TaskResponse])
async def get_task(
    task_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    _: None = _read,
):
    """Get a task by ID."""
    task = await task_service.get_task(db, task_id=task_id, tenant_id=tenant_id)
    return ok(TaskResponse.model_validate(task).model_dump())


@router.put("/{task_id}", response_model=ApiResponse[TaskResponse])
async def update_task(
    task_id: uuid.UUID,
    payload: TaskUpdate,
    expected_version: int = Query(..., description="Current version for optimistic locking"),
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    current_user_id: uuid.UUID = Depends(get_current_user_id),
    _: None = _write,
):
    """Update a task. Requires current version."""
    task = await task_service.update_task(
        db,
        task_id=task_id,
        tenant_id=tenant_id,
        data=payload,
        updated_by=current_user_id,
        expected_version=expected_version,
    )
    return ok(TaskResponse.model_validate(task).model_dump())


@router.delete("/{task_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_task(
    task_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    current_user_id: uuid.UUID = Depends(get_current_user_id),
    _: None = _del,
):
    """Soft-delete a task."""
    await task_service.delete_task(
        db, task_id=task_id, tenant_id=tenant_id, deleted_by=current_user_id
    )


@router.get("/{task_id}/subtasks", response_model=ApiListResponse)
async def list_subtasks(
    task_id: uuid.UUID,
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    _: None = _read,
):
    """List all subtasks for a parent task."""
    items, total = await task_service.list_subtasks(
        db, tenant_id=tenant_id, parent_task_id=task_id, skip=skip, limit=limit
    )
    return paginated([TaskResponse.model_validate(t) for t in items], total=total, skip=skip, limit=limit)


@router.post("/{task_id}/subtasks", response_model=ApiResponse[TaskResponse], status_code=status.HTTP_201_CREATED)
async def create_subtask(
    task_id: uuid.UUID,
    payload: TaskCreate,
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    user_id: uuid.UUID = Depends(get_current_user_id),
    _: None = _write,
):
    """Create a subtask under a parent task."""
    task = await task_service.create_subtask(
        db, parent_task_id=task_id, data=payload, tenant_id=tenant_id, created_by=user_id
    )
    return ok(TaskResponse.model_validate(task).model_dump())
