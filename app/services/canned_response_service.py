"""Canned Response Service — Pre-written responses for support tickets."""
import uuid
import logging
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.repository import GenericRepository
from app.models.canned_response import CannedResponse
from app.schemas.canned_response import CannedResponseCreate, CannedResponseUpdate

logger = logging.getLogger(__name__)
canned_repo = GenericRepository(CannedResponse)


async def create_canned_response(
    db: AsyncSession,
    tenant_id: uuid.UUID,
    data: CannedResponseCreate,
    *,
    created_by: uuid.UUID,
) -> CannedResponse:
    return await canned_repo.create(
        db,
        obj_in={
            "name": data.name,
            "category": data.category,
            "subject": data.subject,
            "body": data.body,
            "is_active": True,
        },
        tenant_id=tenant_id,
        created_by=created_by,
    )


async def list_canned_responses(
    db: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    skip: int = 0,
    limit: int = 50,
    category: str | None = None,
) -> tuple[list[CannedResponse], int]:
    filters = {"is_active": True}
    if category:
        filters["category"] = category
    
    return await canned_repo.list(
        db, tenant_id=tenant_id, skip=skip, limit=limit, filters=filters,
        order_by=CannedResponse.name.asc(),
    )


async def get_canned_response(
    db: AsyncSession,
    tenant_id: uuid.UUID,
    response_id: uuid.UUID,
) -> CannedResponse:
    return await canned_repo.get_or_404(db, id=response_id, tenant_id=tenant_id)


async def update_canned_response(
    db: AsyncSession,
    tenant_id: uuid.UUID,
    response_id: uuid.UUID,
    data: CannedResponseUpdate,
    *,
    updated_by: uuid.UUID,
) -> CannedResponse:
    obj_in = data.model_dump(exclude_unset=True, exclude={"expected_version"})
    return await canned_repo.update(
        db,
        id=response_id,
        tenant_id=tenant_id,
        obj_in=obj_in,
        updated_by=updated_by,
        expected_version=data.expected_version,
    )


async def delete_canned_response(
    db: AsyncSession,
    tenant_id: uuid.UUID,
    response_id: uuid.UUID,
    *,
    deleted_by: uuid.UUID,
) -> bool:
    return await canned_repo.soft_delete(
        db, id=response_id, tenant_id=tenant_id, deleted_by=deleted_by
    )
