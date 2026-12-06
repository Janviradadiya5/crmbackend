import uuid
import logging
from datetime import datetime, timezone
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from fastapi import HTTPException, status

from app.db.repository import GenericRepository
from app.models.automation_history import AutomationHistory
from app.models.automation import AutomationRule

logger = logging.getLogger(__name__)
history_repo = GenericRepository(AutomationHistory)


async def list_history(
    db: AsyncSession,
    tenant_id: uuid.UUID,
    skip: int = 0,
    limit: int = 50,
    rule_id: uuid.UUID | None = None,
    status: str | None = None,
) -> tuple[list[AutomationHistory], int]:
    """List automation history for a tenant, optionally filtered by rule and status."""
    filters = {}
    if rule_id:
        filters["rule_id"] = rule_id
    if status:
        filters["status"] = status
    
    items, total = await history_repo.list(
        db,
        tenant_id=tenant_id,
        skip=skip,
        limit=limit,
        filters=filters,
        order_by=AutomationHistory.created_at.desc(),
    )
    return items, total


async def get_history(
    db: AsyncSession,
    history_id: uuid.UUID,
    tenant_id: uuid.UUID,
) -> AutomationHistory:
    """Get automation history by ID."""
    history = await history_repo.get(db, id=history_id, tenant_id=tenant_id)
    if not history:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Automation history not found"
        )
    return history


async def create_history(
    db: AsyncSession,
    *,
    rule_id: uuid.UUID,
    tenant_id: uuid.UUID,
    trigger_event: str,
    trigger_payload: dict,
) -> AutomationHistory:
    """Create a new automation history record when a rule is triggered."""
    # Validate rule exists
    rule_result = await db.execute(
        select(AutomationRule).where(
            AutomationRule.id == rule_id,
            AutomationRule.tenant_id == tenant_id,
            AutomationRule.is_deleted == False
        )
    )
    rule = rule_result.scalar_one_or_none()
    if not rule:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Automation rule not found"
        )
    
    history = await history_repo.create(
        db,
        obj_in={
            "rule_id": rule_id,
            "trigger_event": trigger_event,
            "trigger_payload": trigger_payload,
            "status": "pending",
            "logs": [],
            "execution_time_ms": 0,
            "created_by_system": True,  # System-generated record
        },
        tenant_id=tenant_id,
        created_by=None,  # NULL for system-created records
    )
    
    logger.info(f"Automation history created for rule {rule_id}, trigger {trigger_event}")
    return history


async def update_history(
    db: AsyncSession,
    *,
    history_id: uuid.UUID,
    tenant_id: uuid.UUID,
    status: str,
    logs: list | None = None,
    execution_time_ms: int | None = None,
) -> AutomationHistory:
    """Update automation history with execution results."""
    obj_in = {"status": status}
    if logs is not None:
        obj_in["logs"] = logs
    if execution_time_ms is not None:
        obj_in["execution_time_ms"] = execution_time_ms
    
    history = await history_repo.update(
        db,
        id=history_id,
        tenant_id=tenant_id,
        obj_in=obj_in,
        updated_by=None,  # NULL for system-updated records
        skip_version_check=True,  # Skip version check for system updates
    )
    
    logger.info(f"Automation history {history_id} updated to status {status}")
    return history
