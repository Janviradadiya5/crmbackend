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
from app.schemas.scheduled_report import (
    ScheduledReportCreate, ScheduledReportUpdate, ScheduledReportResponse,
)
from app.services import scheduled_report_service

router = APIRouter(prefix="/scheduled-reports", tags=["Scheduled Reports"])

_read   = Depends(RoleChecker(["reports:read"]))
_write  = Depends(RoleChecker(["reports:write"]))
_del    = Depends(RoleChecker(["reports:delete"]))


@router.get("/")
async def list_scheduled_reports(
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    _: None = _read,
):
    """List all scheduled reports within the current tenant."""
    items, total = await scheduled_report_service.list_scheduled_reports(
        db, tenant_id=tenant_id, skip=skip, limit=limit
    )
    return paginated(
        [ScheduledReportResponse.model_validate(r).model_dump() for r in items],
        total=total, skip=skip, limit=limit,
    )


@router.post("/", response_model=ApiResponse[ScheduledReportResponse], status_code=status.HTTP_201_CREATED)
async def create_scheduled_report(
    payload: ScheduledReportCreate,
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    user_id: uuid.UUID = Depends(get_current_user_id),
    _: None = _write,
):
    """Create a new scheduled report."""
    report = await scheduled_report_service.create_scheduled_report(
        db, data=payload, tenant_id=tenant_id, created_by=user_id
    )
    return ok(ScheduledReportResponse.model_validate(report).model_dump())


@router.get("/{report_id}", response_model=ApiResponse[ScheduledReportResponse])
async def get_scheduled_report(
    report_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    _: None = _read,
):
    """Get a scheduled report by ID."""
    report = await scheduled_report_service.get_scheduled_report(db, report_id=report_id, tenant_id=tenant_id)
    return ok(ScheduledReportResponse.model_validate(report).model_dump())


@router.put("/{report_id}", response_model=ApiResponse[ScheduledReportResponse])
async def update_scheduled_report(
    report_id: uuid.UUID,
    payload: ScheduledReportUpdate,
    expected_version: int = Query(..., description="Current record version for optimistic locking"),
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    current_user_id: uuid.UUID = Depends(get_current_user_id),
    _: None = _write,
):
    """Update a scheduled report."""
    report = await scheduled_report_service.update_scheduled_report(
        db, report_id=report_id, tenant_id=tenant_id,
        data=payload, updated_by=current_user_id, expected_version=expected_version,
    )
    return ok(ScheduledReportResponse.model_validate(report).model_dump())


@router.delete("/{report_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_scheduled_report(
    report_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    current_user_id: uuid.UUID = Depends(get_current_user_id),
    _: None = _del,
):
    """Soft-delete a scheduled report."""
    await scheduled_report_service.delete_scheduled_report(
        db, report_id=report_id, tenant_id=tenant_id, deleted_by=current_user_id
    )
