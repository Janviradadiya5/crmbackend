from app.core.responses import ok, paginated, ApiResponse, ApiListResponse
from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
import uuid

from app.db.session import get_db
from app.api.dependencies.auth import (
    get_current_user_id,
    get_current_tenant_id,
    RoleChecker,
)
from app.models.user import User
from app.schemas.user import (
    UserCreate, UserUpdate, UserResponse, UserListResponse,
    ChangePasswordRequest, ForgotPasswordRequest, ResetPasswordRequest,
)
from app.services import user_service

router = APIRouter(prefix="/users", tags=["Users Management"])

_read   = Depends(RoleChecker(["users:read"]))
_write  = Depends(RoleChecker(["users:write"]))
_invite = Depends(RoleChecker(["users:invite"]))
_del    = Depends(RoleChecker(["users:delete"]))


@router.get("/")
async def list_users(
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    is_active: bool | None = Query(None, description="Filter by active status"),
    role_id: uuid.UUID | None = Query(None, description="Filter by role"),
    search: str | None = Query(None, description="Search by name or email"),
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    _: None = _read,
):
    """List all users within the current tenant with optional filters and search."""
    items, total = await user_service.list_users(
        db, tenant_id=tenant_id, skip=skip, limit=limit,
        is_active=is_active, role_id=role_id, search=search
    )
    return paginated([UserResponse.model_validate(u) for u in items], total=total, skip=skip, limit=limit)


@router.post("/invite", response_model=ApiResponse[dict], status_code=status.HTTP_201_CREATED)
async def invite_user(
    payload: UserCreate,
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    user_id: uuid.UUID = Depends(get_current_user_id),
    _: None = _invite,
):
    """Invite a new team member to the tenant. A temporary password is emailed to them."""
    result = await user_service.invite_user(db, data=payload, tenant_id=tenant_id, invited_by=user_id)
    return ok(result)


@router.get("/me", response_model=ApiResponse[UserResponse])
async def get_current_user(
    current_user_id: uuid.UUID = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    _: None = _read,
):
    """Get the currently authenticated user's profile."""
    user = await user_service.get_user(db, user_id=current_user_id, tenant_id=tenant_id)
    return ok(UserResponse.model_validate(user).model_dump())


@router.get("/{user_id}", response_model=ApiResponse[UserResponse])
async def get_user(
    user_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    _: None = _read,
):
    user = await user_service.get_user(db, user_id=user_id, tenant_id=tenant_id)
    return ok(UserResponse.model_validate(user).model_dump())


@router.put("/{user_id}", response_model=ApiResponse[UserResponse])
async def update_user(
    user_id: uuid.UUID,
    payload: UserUpdate,
    expected_version: int = Query(..., description="Current record version for optimistic locking"),
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    current_user_id: uuid.UUID = Depends(get_current_user_id),
    _: None = _write,
):
    """Update a user's profile or role. Requires current version for conflict safety."""
    user = await user_service.update_user(
        db, user_id=user_id, tenant_id=tenant_id,
        data=payload, updated_by=current_user_id, expected_version=expected_version,
    )
    return ok(UserResponse.model_validate(user).model_dump())


@router.delete("/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def deactivate_user(
    user_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    current_user_id: uuid.UUID = Depends(get_current_user_id),
    _: None = _del,
):
    """Deactivate a user account. Data is preserved; they cannot log in."""
    await user_service.deactivate_user(
        db, user_id=user_id, tenant_id=tenant_id, deactivated_by=current_user_id
    )


@router.get("/{user_id}/login-history", response_model=ApiResponse[list])
async def get_login_history(
    user_id: uuid.UUID,
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    current_user_id: uuid.UUID = Depends(get_current_user_id),
    _: None = _read,
):
    """
    Get login history for a user.
    Returns paginated list of login events (IP, user-agent, timestamp).
    Users can view their own history; admins can view any user's history.
    """
    history = await user_service.get_login_history(
        db, user_id=user_id, tenant_id=tenant_id, skip=skip, limit=limit
    )
    return ok(history)
