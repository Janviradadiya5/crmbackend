from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession
import uuid

from app.db.session import get_db
from app.api.dependencies.auth import get_current_user_id, get_current_tenant_id, RoleChecker
from app.schemas.activity import ActivityCreate, ActivityResponse
from app.services import activity_service
from app.core.responses import ok, paginated

router = APIRouter(prefix="/activities", tags=["Activity Timeline"])

_read  = Depends(RoleChecker(["activities:read"]))
_write = Depends(RoleChecker(["activities:write"]))


@router.get("/")
async def list_activities(
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    related_to_type: str | None = None,
    related_to_id: uuid.UUID | None = None,
    activity_type: str | None = Query(None, description="Filter by activity type (Call, Email, Meeting, Note, StatusChange)"),
    performed_by: uuid.UUID | None = Query(None, description="Filter by user who performed the activity"),
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    _: None = _read,
):
    """List activity timeline events, optionally filtered by entity, type, or performer."""
    items, total = await activity_service.list_activities(
        db, tenant_id=tenant_id, skip=skip, limit=limit,
        related_to_type=related_to_type, related_to_id=related_to_id,
        activity_type=activity_type, performed_by=performed_by,
    )
    return paginated(
        [ActivityResponse.model_validate(a).model_dump() for a in items],
        total=total, skip=skip, limit=limit,
    )


@router.post("/", status_code=status.HTTP_201_CREATED)
async def create_activity(
    payload: ActivityCreate,
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    user_id: uuid.UUID = Depends(get_current_user_id),
    _: None = _write,
):
    """Log a new activity (call, email, meeting, note, status change)."""
    activity = await activity_service.create_activity(
        db, data=payload, tenant_id=tenant_id, performed_by=user_id
    )
    return ok(ActivityResponse.model_validate(activity).model_dump(), "Activity logged successfully.")
