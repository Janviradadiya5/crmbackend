from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession
import uuid

from app.db.session import get_db
from app.api.dependencies.auth import get_current_user_id, get_current_tenant_id, RoleChecker
from app.schemas.notification import NotificationResponse
from app.services import notification_service
from app.core.responses import ok, paginated

router = APIRouter(prefix="/notifications", tags=["Notifications"])

_read = Depends(RoleChecker(["notifications:read"]))
_write = Depends(RoleChecker(["notifications:write"]))


@router.get("/")
async def list_notifications(
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    unread_only: bool = Query(False),
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    user_id: uuid.UUID = Depends(get_current_user_id),
    _: None = _read,
):
    """List in-app notifications for the current user."""
    items, total = await notification_service.list_notifications(
        db, tenant_id=tenant_id, user_id=user_id,
        unread_only=unread_only, skip=skip, limit=limit,
    )
    return paginated(
        [NotificationResponse.model_validate(n).model_dump() for n in items],
        total=total, skip=skip, limit=limit,
    )


@router.get("/unread-count")
async def get_unread_count(
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    user_id: uuid.UUID = Depends(get_current_user_id),
    _: None = _read,
):
    """Get count of unread notifications for the current user."""
    count = await notification_service.get_unread_count(
        db, tenant_id=tenant_id, user_id=user_id
    )
    return ok({"unread_count": count})


@router.put("/{notification_id}/read")
@router.patch("/{notification_id}/read")
async def mark_notification_read(
    notification_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    user_id: uuid.UUID = Depends(get_current_user_id),
    _: None = _write,
):
    """Mark a notification as read."""
    notif = await notification_service.mark_as_read(
        db, notification_id=notification_id, tenant_id=tenant_id, user_id=user_id
    )
    return ok(NotificationResponse.model_validate(notif).model_dump(), "Notification marked as read.")


@router.post("/read-all")
@router.patch("/read-all")
async def mark_all_notifications_read(
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    user_id: uuid.UUID = Depends(get_current_user_id),
    _: None = _write,
):
    """Mark all notifications for the current user as read."""
    count = await notification_service.mark_all_as_read(
        db, tenant_id=tenant_id, user_id=user_id
    )
    return ok({"marked_read_count": count}, f"Marked {count} notifications as read.")
