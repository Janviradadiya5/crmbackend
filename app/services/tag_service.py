"""
TagService — Business logic for tag management.
Composes GenericRepository.
"""
import uuid
import logging
from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.db.repository import GenericRepository
from app.models.tag import Tag, CustomerTag
from app.models.customer import Customer
from app.schemas.tag import TagCreate, TagUpdate, CustomerTagCreate

logger = logging.getLogger(__name__)

tag_repo = GenericRepository(Tag)
customer_tag_repo = GenericRepository(CustomerTag)


async def create_tag(
    db: AsyncSession,
    *,
    data: TagCreate,
    tenant_id: uuid.UUID,
    created_by: uuid.UUID,
) -> Tag:
    # Check for duplicate tag name in tenant
    existing = await tag_repo.exists(db, tenant_id=tenant_id, filters={"name": data.name})
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"A tag with name '{data.name}' already exists.",
        )
    
    obj_in = data.model_dump(exclude_unset=True)
    tag = await tag_repo.create(
        db, obj_in=obj_in, tenant_id=tenant_id, created_by=created_by
    )
    logger.info(f"Tag created: {tag.id} by {created_by} in tenant {tenant_id}")
    return tag


async def list_tags(
    db: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    skip: int = 0,
    limit: int = 50,
) -> tuple[list[Tag], int]:
    return await tag_repo.list(db, tenant_id=tenant_id, skip=skip, limit=limit)


async def get_tag(
    db: AsyncSession,
    *,
    tag_id: uuid.UUID,
    tenant_id: uuid.UUID,
) -> Tag:
    return await tag_repo.get_or_404(db, id=tag_id, tenant_id=tenant_id)


async def update_tag(
    db: AsyncSession,
    *,
    tag_id: uuid.UUID,
    tenant_id: uuid.UUID,
    data: TagUpdate,
    updated_by: uuid.UUID,
    expected_version: int,
) -> Tag:
    obj_in = data.model_dump(exclude_unset=True)
    
    # Check for duplicate tag name if name is being changed
    if "name" in obj_in:
        existing = await tag_repo.get_or_404(db, id=tag_id, tenant_id=tenant_id)
        if existing.name != obj_in["name"]:
            duplicate = await tag_repo.exists(db, tenant_id=tenant_id, filters={"name": obj_in["name"]})
            if duplicate:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"A tag with name '{obj_in['name']}' already exists.",
                )
    
    tag = await tag_repo.update(
        db,
        id=tag_id,
        tenant_id=tenant_id,
        obj_in=obj_in,
        updated_by=updated_by,
        expected_version=expected_version,
    )
    return tag


async def delete_tag(
    db: AsyncSession,
    *,
    tag_id: uuid.UUID,
    tenant_id: uuid.UUID,
    deleted_by: uuid.UUID,
) -> bool:
    return await tag_repo.soft_delete(
        db, id=tag_id, tenant_id=tenant_id, deleted_by=deleted_by
    )


async def add_tag_to_customer(
    db: AsyncSession,
    *,
    data: CustomerTagCreate,
    tenant_id: uuid.UUID,
    created_by: uuid.UUID,
) -> CustomerTag:
    # Validate customer exists
    from app.db.repository import GenericRepository
    customer_repo = GenericRepository(Customer)
    await customer_repo.get_or_404(db, id=data.customer_id, tenant_id=tenant_id)
    
    # Validate tag exists
    await tag_repo.get_or_404(db, id=data.tag_id, tenant_id=tenant_id)
    
    # Check if tag is already assigned to customer
    existing = await customer_tag_repo.exists(
        db, tenant_id=tenant_id, filters={"customer_id": data.customer_id, "tag_id": data.tag_id}
    )
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This tag is already assigned to the customer.",
        )
    
    obj_in = data.model_dump()
    customer_tag = await customer_tag_repo.create(
        db, obj_in=obj_in, tenant_id=tenant_id, created_by=created_by
    )
    logger.info(f"Tag {data.tag_id} assigned to customer {data.customer_id}")
    return customer_tag


async def remove_tag_from_customer(
    db: AsyncSession,
    *,
    customer_id: uuid.UUID,
    tag_id: uuid.UUID,
    tenant_id: uuid.UUID,
    deleted_by: uuid.UUID,
) -> bool:
    # Find the customer_tag record
    stmt = select(CustomerTag).where(
        CustomerTag.customer_id == customer_id,
        CustomerTag.tag_id == tag_id,
        CustomerTag.tenant_id == tenant_id,
        CustomerTag.is_deleted == False
    )
    result = await db.execute(stmt)
    customer_tag = result.scalar_one_or_none()
    
    if not customer_tag:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Tag assignment not found.",
        )
    
    return await customer_tag_repo.soft_delete(
        db, id=customer_tag.id, tenant_id=tenant_id, deleted_by=deleted_by
    )


async def get_customer_tags(
    db: AsyncSession,
    *,
    customer_id: uuid.UUID,
    tenant_id: uuid.UUID,
) -> list[Tag]:
    """Get all tags assigned to a specific customer."""
    stmt = select(Tag).join(CustomerTag).where(
        CustomerTag.customer_id == customer_id,
        CustomerTag.tenant_id == tenant_id,
        CustomerTag.is_deleted == False,
        Tag.is_deleted == False
    )
    result = await db.execute(stmt)
    return list(result.scalars().all())
