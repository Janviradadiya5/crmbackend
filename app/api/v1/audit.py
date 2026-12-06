from app.core.responses import ok, paginated, ApiResponse, ApiListResponse
from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession
import uuid

from app.db.session import get_db
from app.api.dependencies.auth import get_current_tenant_id, RoleChecker
from app.schemas.audit import AuditLogListResponse, AuditLogResponse
from app.services import audit_service

router = APIRouter(prefix="/audit", tags=["Audit Logs"])

_read = Depends(RoleChecker(["audit:read"]))


@router.get("/")
async def list_audit_logs(
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    entity_type: str | None = None,
    entity_id: uuid.UUID | None = None,
    user_id: uuid.UUID | None = None,
    action: str | None = None,
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    _: None = _read,
):
    """
    List global audit logs for this tenant.
    Filters: entity_type, entity_id, user_id, action.
    """
    items, total = await audit_service.list_audit_logs(
        db,
        tenant_id=tenant_id,
        skip=skip,
        limit=limit,
        entity_type=entity_type,
        entity_id=entity_id,
        user_id=user_id,
        action=action,
    )
    return paginated([AuditLogResponse.model_validate(log) for log in items], total=total, skip=skip, limit=limit)
