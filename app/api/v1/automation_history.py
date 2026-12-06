from app.core.responses import ok, paginated, ApiResponse, ApiListResponse
from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession
import uuid

from app.db.session import get_db
from app.api.dependencies.auth import (
    get_current_tenant_id,
    RoleChecker,
)
from app.schemas.automation_history import (
    AutomationHistoryResponse, AutomationHistoryListResponse
)
from app.services import automation_history_service

router = APIRouter(prefix="/automations/history", tags=["Automation History"])

_read = Depends(RoleChecker(["automations:read"]))


@router.get("/")
async def list_automation_history(
    rule_id: uuid.UUID | None = Query(None, description="Filter by automation rule"),
    status: str | None = Query(None, description="Filter by status"),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    _: None = _read,
):
    """List automation execution history, optionally filtered by rule and status."""
    items, total = await automation_history_service.list_history(
        db, tenant_id=tenant_id, skip=skip, limit=limit, rule_id=rule_id, status=status
    )
    return paginated([AutomationHistoryResponse.model_validate(h) for h in items], total=total, skip=skip, limit=limit)


@router.get("/{history_id}", response_model=ApiResponse[AutomationHistoryResponse])
async def get_automation_history(
    history_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    _: None = _read,
):
    """Get automation history by ID."""
    history = await automation_history_service.get_history(db, history_id=history_id, tenant_id=tenant_id)
    return ok(AutomationHistoryResponse.model_validate(history).model_dump())
