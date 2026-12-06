"""
AuditService — Read-only service for fetching global audit logs.
"""
import uuid
import logging
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func

from app.db.repository import GenericRepository
from app.models.audit import AuditLog

logger = logging.getLogger(__name__)
audit_repo = GenericRepository(AuditLog)


async def list_audit_logs(
    db: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    skip: int = 0,
    limit: int = 50,
    entity_type: str | None = None,
    entity_id: uuid.UUID | None = None,
    user_id: uuid.UUID | None = None,
    action: str | None = None,
) -> tuple[list[AuditLog], int]:
    """
    Fetch audit logs for a tenant, optionally filtered by entity or user.
    """
    filters = {}
    if entity_type:
        filters["entity_type"] = entity_type
    if entity_id:
        filters["entity_id"] = entity_id
    if user_id:
        filters["performed_by"] = user_id
    if action:
        filters["action"] = action
        
    return await audit_repo.list(db, tenant_id=tenant_id, skip=skip, limit=limit, filters=filters, order_by=AuditLog.created_at.desc())
