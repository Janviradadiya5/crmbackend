"""Activity Timeline Service"""
import uuid
import logging
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.repository import GenericRepository
from app.models.activity import Activity
from app.schemas.activity import ActivityCreate

logger = logging.getLogger(__name__)
activity_repo = GenericRepository(Activity)


async def create_activity(
    db: AsyncSession,
    *,
    data: ActivityCreate,
    tenant_id: uuid.UUID,
    performed_by: uuid.UUID,
) -> Activity:
    payload = data.model_dump()
    # ActivityCreate uses field name "metadata_" (to avoid collision with Python built-in)
    # but the Activity model column is named "metadata" via mapped_column("metadata", ...)
    # SQLAlchemy uses the Python attribute name "metadata_", so we keep the key as-is.
    payload["performed_by"] = performed_by
    return await activity_repo.create(
        db, obj_in=payload, tenant_id=tenant_id, created_by=performed_by
    )


async def list_activities(
    db: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    related_to_type: str | None = None,
    related_to_id: uuid.UUID | None = None,
    activity_type: str | None = None,
    performed_by: uuid.UUID | None = None,
    skip: int = 0,
    limit: int = 50,
) -> tuple[list[Activity], int]:
    """
    List activities with optional filters.
    Filters: related_to_type, related_to_id, activity_type (type), performed_by
    """
    filters = {}
    if related_to_type:
        filters["related_to_type"] = related_to_type
    if related_to_id:
        filters["related_to_id"] = related_to_id
    if activity_type:
        filters["type"] = activity_type
    if performed_by:
        filters["performed_by"] = performed_by
    return await activity_repo.list(
        db, tenant_id=tenant_id, skip=skip, limit=limit,
        filters=filters, order_by=Activity.created_at.desc()
    )
