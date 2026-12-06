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
from app.schemas.tag import (
    TagCreate, TagUpdate, TagResponse, TagListResponse,
    CustomerTagCreate, CustomerTagResponse
)
from app.services import tag_service

router = APIRouter(prefix="/tags", tags=["Tags"])

_read   = Depends(RoleChecker(["tags:read"]))
_write  = Depends(RoleChecker(["tags:write"]))
_del    = Depends(RoleChecker(["tags:delete"]))


@router.get("/")
async def list_tags(
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    _: None = _read,
):
    """List all tags within the current tenant."""
    items, total = await tag_service.list_tags(
        db, tenant_id=tenant_id, skip=skip, limit=limit
    )
    return paginated([TagResponse.model_validate(t) for t in items], total=total, skip=skip, limit=limit)


@router.post("/", response_model=ApiResponse[TagResponse], status_code=status.HTTP_201_CREATED)
async def create_tag(
    payload: TagCreate,
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    user_id: uuid.UUID = Depends(get_current_user_id),
    _: None = _write,
):
    """Create a new tag."""
    tag = await tag_service.create_tag(
        db, data=payload, tenant_id=tenant_id, created_by=user_id
    )
    return ok(TagResponse.model_validate(tag).model_dump())


@router.get("/{tag_id}", response_model=ApiResponse[TagResponse])
async def get_tag(
    tag_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    _: None = _read,
):
    """Get a tag by ID."""
    tag = await tag_service.get_tag(db, tag_id=tag_id, tenant_id=tenant_id)
    return ok(TagResponse.model_validate(tag).model_dump())


@router.put("/{tag_id}", response_model=ApiResponse[TagResponse])
async def update_tag(
    tag_id: uuid.UUID,
    payload: TagUpdate,
    expected_version: int = Query(..., description="Current record version for optimistic locking"),
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    current_user_id: uuid.UUID = Depends(get_current_user_id),
    _: None = _write,
):
    """Update a tag."""
    tag = await tag_service.update_tag(
        db, tag_id=tag_id, tenant_id=tenant_id,
        data=payload, updated_by=current_user_id, expected_version=expected_version,
    )
    return ok(TagResponse.model_validate(tag).model_dump())


@router.delete("/{tag_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_tag(
    tag_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    current_user_id: uuid.UUID = Depends(get_current_user_id),
    _: None = _del,
):
    """Soft-delete a tag."""
    await tag_service.delete_tag(
        db, tag_id=tag_id, tenant_id=tenant_id, deleted_by=current_user_id
    )


@router.post("/assign", response_model=ApiResponse[CustomerTagResponse], status_code=status.HTTP_201_CREATED)
async def assign_tag_to_customer(
    payload: CustomerTagCreate,
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    user_id: uuid.UUID = Depends(get_current_user_id),
    _: None = _write,
):
    """Assign a tag to a customer."""
    customer_tag = await tag_service.add_tag_to_customer(
        db, data=payload, tenant_id=tenant_id, created_by=user_id
    )
    return ok(CustomerTagResponse.model_validate(customer_tag).model_dump())


@router.delete("/customers/{customer_id}/tags/{tag_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_tag_from_customer(
    customer_id: uuid.UUID,
    tag_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    current_user_id: uuid.UUID = Depends(get_current_user_id),
    _: None = _del,
):
    """Remove a tag from a customer."""
    await tag_service.remove_tag_from_customer(
        db, customer_id=customer_id, tag_id=tag_id, tenant_id=tenant_id, deleted_by=current_user_id
    )


@router.get("/customers/{customer_id}", response_model=ApiResponse[list[TagResponse]])
async def get_customer_tags(
    customer_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    _: None = _read,
):
    """Get all tags assigned to a customer."""
    tags = await tag_service.get_customer_tags(db, customer_id=customer_id, tenant_id=tenant_id)
    return ok([TagResponse.model_validate(t).model_dump() for t in tags])
