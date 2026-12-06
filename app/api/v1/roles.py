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
from app.schemas.role import RoleCreate, RoleUpdate, RoleResponse
from app.services import role_service

router = APIRouter(prefix="/roles", tags=["Roles & Permissions"])

# ─── Dependency shortcuts ───────────────────────────────────────────
_read  = Depends(RoleChecker(["roles:read"]))
_write = Depends(RoleChecker(["roles:write"]))
_del   = Depends(RoleChecker(["roles:delete"]))


@router.get("/")
async def list_roles(
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    search: str | None = Query(None, description="Search by name or description"),
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    _: None = _read,
):
    """List all roles for the current tenant with optional search."""
    items, total = await role_service.list_roles(
        db, tenant_id=tenant_id, skip=skip, limit=limit, search=search
    )
    return paginated([RoleResponse.model_validate(r) for r in items], total=total, skip=skip, limit=limit)


@router.post("/", response_model=ApiResponse[RoleResponse], status_code=status.HTTP_201_CREATED)
async def create_role(
    payload: RoleCreate,
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    user_id: uuid.UUID = Depends(get_current_user_id),
    _: None = _write,
):
    """Create a custom role with specified permissions."""
    role = await role_service.create_role(db, data=payload, tenant_id=tenant_id, created_by=user_id)
    return ok(RoleResponse.model_validate(role).model_dump())


@router.get("/{role_id}", response_model=ApiResponse[RoleResponse])
async def get_role(
    role_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    _: None = _read,
):
    role = await role_service.get_role(db, role_id=role_id, tenant_id=tenant_id)
    return ok(RoleResponse.model_validate(role).model_dump())


@router.put("/{role_id}", response_model=ApiResponse[RoleResponse])
async def update_role(
    role_id: uuid.UUID,
    payload: RoleUpdate,
    expected_version: int = Query(..., description="Current record version for optimistic locking"),
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    user_id: uuid.UUID = Depends(get_current_user_id),
    _: None = _write,
):
    """Update role name, description, or permissions. Requires current version for conflict safety."""
    role = await role_service.update_role(
        db, role_id=role_id, tenant_id=tenant_id,
        data=payload, updated_by=user_id, expected_version=expected_version,
    )
    return ok(RoleResponse.model_validate(role).model_dump())


@router.delete("/{role_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_role(
    role_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    user_id: uuid.UUID = Depends(get_current_user_id),
    _: None = _del,
):
    """Soft-delete a role. The Admin role is protected and cannot be deleted."""
    await role_service.delete_role(db, role_id=role_id, tenant_id=tenant_id, deleted_by=user_id)
