"""Notification Service — in-app notifications for users."""
import uuid
import logging
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.repository import GenericRepository
from app.models.notification import Notification

logger = logging.getLogger(__name__)
notification_repo = GenericRepository(Notification)


async def create_notification(
    db: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    user_id: uuid.UUID,
    type: str,
    message: str,
    action_url: str | None = None,
    created_by: uuid.UUID | None = None,
) -> Notification:
    payload = {
        "user_id": user_id,
        "type": type,
        "message": message,
        "action_url": action_url,
        "is_read": False,
    }
    return await notification_repo.create(
        db, obj_in=payload,
        tenant_id=tenant_id,
        created_by=created_by or user_id,
    )


async def list_notifications(
    db: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    user_id: uuid.UUID,
    unread_only: bool = False,
    skip: int = 0,
    limit: int = 50,
) -> tuple[list[Notification], int]:
    filters: dict = {"user_id": user_id}
    if unread_only:
        filters["is_read"] = False
    return await notification_repo.list(
        db, tenant_id=tenant_id, skip=skip, limit=limit,
        filters=filters, order_by=Notification.created_at.desc()
    )


async def mark_as_read(
    db: AsyncSession,
    *,
    notification_id: uuid.UUID,
    tenant_id: uuid.UUID,
    user_id: uuid.UUID,
) -> Notification:
    return await notification_repo.update(
        db,
        id=notification_id,
        tenant_id=tenant_id,
        obj_in={"is_read": True},
        updated_by=user_id,
        skip_version_check=True,  # System update — no optimistic lock needed for read-status toggle
    )


async def mark_all_as_read(
    db: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    user_id: uuid.UUID,
) -> int:
    """Mark all notifications for a user as read."""
    from sqlalchemy import select, update
    stmt = (
        update(Notification)
        .where(
            Notification.user_id == user_id,
            Notification.tenant_id == tenant_id,
            Notification.is_read == False,
            Notification.is_deleted == False
        )
        .values(is_read=True)
    )
    result = await db.execute(stmt)
    await db.commit()
    return result.rowcount


async def get_unread_count(
    db: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    user_id: uuid.UUID,
) -> int:
    """Get count of unread notifications for a user."""
    filters: dict = {"user_id": user_id, "is_read": False}
    _, total = await notification_repo.list(
        db, tenant_id=tenant_id, skip=0, limit=1, filters=filters
    )
    return total
