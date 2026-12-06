"""
RoleService — Business logic layer for role management.
Never writes raw queries; composes GenericRepository.
"""
import uuid
import logging
from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.repository import GenericRepository
from app.models.role import Role
from app.schemas.role import RoleCreate, RoleUpdate, VALID_PERMISSIONS

logger = logging.getLogger(__name__)

# Repository instance — shared, stateless
role_repo = GenericRepository(Role)


def _validate_permissions(permissions: list[str]) -> None:
    """Reject any permission string not in the canonical list."""
    invalid = [p for p in permissions if p not in VALID_PERMISSIONS]
    if invalid:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Invalid permissions: {invalid}. Must be from the canonical permission list.",
        )


async def create_role(
    db: AsyncSession,
    *,
    data: RoleCreate,
    tenant_id: uuid.UUID,
    created_by: uuid.UUID,
) -> Role:
    _validate_permissions(data.permissions)

    # Prevent duplicate role names within a tenant
    duplicate = await role_repo.exists(
        db, tenant_id=tenant_id, filters={"name": data.name}
    )
    if duplicate:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"A role named '{data.name}' already exists in this tenant.",
        )

    role = await role_repo.create(
        db, obj_in=data, tenant_id=tenant_id, created_by=created_by
    )
    logger.info(f"Role created: {role.id} ({role.name}) in tenant {tenant_id}")
    return role


async def list_roles(
    db: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    skip: int = 0,
    limit: int = 50,
    search: str | None = None,
) -> tuple[list[Role], int]:
    """
    List roles with optional search.
    Search: searches across name and description
    """
    from sqlalchemy import or_
    
    # Build search filter if provided
    search_filter = None
    if search:
        search_filter = or_(
            Role.name.ilike(f"%{search}%"),
            Role.description.ilike(f"%{search}%"),
        )
    
    return await role_repo.list(
        db, 
        tenant_id=tenant_id, 
        skip=skip, 
        limit=limit,
        search_filter=search_filter
    )


async def get_role(
    db: AsyncSession,
    *,
    role_id: uuid.UUID,
    tenant_id: uuid.UUID,
) -> Role:
    return await role_repo.get_or_404(db, id=role_id, tenant_id=tenant_id)


async def update_role(
    db: AsyncSession,
    *,
    role_id: uuid.UUID,
    tenant_id: uuid.UUID,
    data: RoleUpdate,
    updated_by: uuid.UUID,
    expected_version: int,
) -> Role:
    if data.permissions is not None:
        _validate_permissions(data.permissions)

    return await role_repo.update(
        db,
        id=role_id,
        tenant_id=tenant_id,
        obj_in=data,
        updated_by=updated_by,
        expected_version=expected_version,
    )


async def delete_role(
    db: AsyncSession,
    *,
    role_id: uuid.UUID,
    tenant_id: uuid.UUID,
    deleted_by: uuid.UUID,
) -> bool:
    # Prevent deleting the Admin role — tenant would be locked out
    role = await role_repo.get_or_404(db, id=role_id, tenant_id=tenant_id)
    if role.name.lower() == "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="The Admin role cannot be deleted.",
        )
    return await role_repo.soft_delete(
        db, id=role_id, tenant_id=tenant_id, deleted_by=deleted_by
    )
