"""
ScheduledReportService — Business logic for scheduled report management.
Composes GenericRepository.
"""
import uuid
import logging
from datetime import datetime, timezone, timedelta
from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.repository import GenericRepository
from app.models.scheduled_report import ScheduledReport
from app.schemas.scheduled_report import ScheduledReportCreate, ScheduledReportUpdate

logger = logging.getLogger(__name__)

scheduled_report_repo = GenericRepository(ScheduledReport)

_NEXT_SEND_DELTA: dict[str, timedelta] = {
    "daily":   timedelta(days=1),
    "weekly":  timedelta(weeks=1),
    "monthly": timedelta(days=30),
}


def _calc_next_send(frequency: str) -> datetime:
    delta = _NEXT_SEND_DELTA.get(frequency.lower(), timedelta(weeks=1))
    return datetime.now(timezone.utc) + delta


async def create_scheduled_report(
    db: AsyncSession,
    *,
    data: ScheduledReportCreate,
    tenant_id: uuid.UUID,
    created_by: uuid.UUID,
) -> ScheduledReport:
    obj_in = {
        "name": data.name,
        "report_type": data.report_type,
        "schedule": data.frequency,          # model column is 'schedule'
        "recipients": ",".join(data.recipients),  # stored as comma-separated
        "next_send_at": _calc_next_send(data.frequency),
        "is_active": True,
        "created_by_user_id": created_by,
    }
    report = await scheduled_report_repo.create(
        db, obj_in=obj_in, tenant_id=tenant_id, created_by=created_by
    )
    logger.info(f"Scheduled report created: {report.id} by {created_by} in tenant {tenant_id}")
    return report


async def list_scheduled_reports(
    db: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    skip: int = 0,
    limit: int = 50,
) -> tuple[list[ScheduledReport], int]:
    return await scheduled_report_repo.list(db, tenant_id=tenant_id, skip=skip, limit=limit)


async def get_scheduled_report(
    db: AsyncSession,
    *,
    report_id: uuid.UUID,
    tenant_id: uuid.UUID,
) -> ScheduledReport:
    return await scheduled_report_repo.get_or_404(db, id=report_id, tenant_id=tenant_id)


async def update_scheduled_report(
    db: AsyncSession,
    *,
    report_id: uuid.UUID,
    tenant_id: uuid.UUID,
    data: ScheduledReportUpdate,
    updated_by: uuid.UUID,
    expected_version: int,
) -> ScheduledReport:
    obj_in: dict = {}

    if data.name is not None:
        obj_in["name"] = data.name
    if data.report_type is not None:
        obj_in["report_type"] = data.report_type
    if data.frequency is not None:
        obj_in["schedule"] = data.frequency
        obj_in["next_send_at"] = _calc_next_send(data.frequency)
    if data.recipients is not None:
        obj_in["recipients"] = ",".join(data.recipients)
    if data.is_active is not None:
        obj_in["is_active"] = data.is_active

    return await scheduled_report_repo.update(
        db,
        id=report_id,
        tenant_id=tenant_id,
        obj_in=obj_in,
        updated_by=updated_by,
        expected_version=expected_version,
    )


async def delete_scheduled_report(
    db: AsyncSession,
    *,
    report_id: uuid.UUID,
    tenant_id: uuid.UUID,
    deleted_by: uuid.UUID,
) -> bool:
    return await scheduled_report_repo.soft_delete(
        db, id=report_id, tenant_id=tenant_id, deleted_by=deleted_by
    )


async def update_last_sent(
    db: AsyncSession,
    *,
    report_id: uuid.UUID,
    tenant_id: uuid.UUID,
) -> ScheduledReport:
    """Update last_sent_at and recalculate next_send_at after a report is dispatched."""
    report = await scheduled_report_repo.get_or_404(db, id=report_id, tenant_id=tenant_id)
    obj_in = {
        "last_sent_at": datetime.now(timezone.utc),
        "next_send_at": _calc_next_send(report.schedule or "weekly"),
    }
    return await scheduled_report_repo.update(
        db,
        id=report_id,
        tenant_id=tenant_id,
        obj_in=obj_in,
        updated_by=report.created_by,      # system update — use record owner
        skip_version_check=True,
    )
