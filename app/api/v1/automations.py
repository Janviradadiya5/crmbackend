from app.core.responses import ok, paginated, ApiResponse, ApiListResponse
from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession
import uuid

from app.db.session import get_db
from app.api.dependencies.auth import get_current_user_id, get_current_tenant_id, RoleChecker
from app.schemas.automation import (
    AutomationRuleCreate, AutomationRuleUpdate,
    AutomationRuleResponse, AutomationRuleListResponse,
    DeadLetterJobResponse, DeadLetterJobListResponse,
)
from app.services import automation_service

router = APIRouter(prefix="/automations", tags=["Automation Engine"])

_read  = Depends(RoleChecker(["automations:read"]))
_write = Depends(RoleChecker(["automations:write"]))


@router.get("/", response_model=None)
async def list_rules(
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    _: None = _read,
):
    """List all automation rules for this tenant."""
    items, total = await automation_service.list_rules(
        db, tenant_id=tenant_id, skip=skip, limit=limit
    )
    return paginated([AutomationRuleResponse.model_validate(r) for r in items], total=total, skip=skip, limit=limit)


@router.post("/", response_model=ApiResponse[AutomationRuleResponse], status_code=status.HTTP_201_CREATED)
async def create_rule(
    payload: AutomationRuleCreate,
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    user_id: uuid.UUID = Depends(get_current_user_id),
    _: None = _write,
):
    """Create a new automation rule (Trigger → Conditions → Actions)."""
    rule = await automation_service.create_rule(
        db, data=payload, tenant_id=tenant_id, created_by=user_id
    )
    return ok(AutomationRuleResponse.model_validate(rule).model_dump())


# NOTE: static sub-paths (/dlq) MUST come BEFORE path-param routes (/{rule_id})
# to avoid FastAPI treating "dlq" as a rule_id UUID.

@router.get("/dlq", response_model=ApiResponse[DeadLetterJobListResponse])
async def list_dlq(
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    _: None = _read,
):
    """View dead letter jobs (permanently failed background tasks)."""
    items, total = await automation_service.list_dlq(
        db, tenant_id=tenant_id, skip=skip, limit=limit
    )
    return paginated([DeadLetterJobResponse.model_validate(j) for j in items], total=total, skip=skip, limit=limit)


@router.get("/{rule_id}", response_model=ApiResponse[AutomationRuleResponse])
async def get_rule(
    rule_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    _: None = _read,
):
    """Get a single automation rule by ID."""
    rule = await automation_service.get_rule(db, rule_id=rule_id, tenant_id=tenant_id)
    return ok(AutomationRuleResponse.model_validate(rule).model_dump())


@router.put("/{rule_id}", response_model=ApiResponse[AutomationRuleResponse])
async def update_rule(
    rule_id: uuid.UUID,
    payload: AutomationRuleUpdate,
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    user_id: uuid.UUID = Depends(get_current_user_id),
    _: None = _write,
):
    """Update an automation rule. Requires expected_version for optimistic locking."""
    rule = await automation_service.update_rule(
        db, rule_id=rule_id, tenant_id=tenant_id,
        data=payload, updated_by=user_id,
    )
    return ok(AutomationRuleResponse.model_validate(rule).model_dump())


@router.delete("/{rule_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_rule(
    rule_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    user_id: uuid.UUID = Depends(get_current_user_id),
    _: None = _write,
):
    """Soft-delete an automation rule."""
    await automation_service.delete_rule(
        db, rule_id=rule_id, tenant_id=tenant_id, deleted_by=user_id
    )
