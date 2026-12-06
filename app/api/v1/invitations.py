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
from app.schemas.invitation import (
    InvitationCreate, InvitationResponse, InvitationListResponse,
    InvitationAccept, InvitationResend
)
from app.services import invitation_service

router = APIRouter(prefix="/invitations", tags=["User Invitations"])

_read   = Depends(RoleChecker(["users:read"]))
_write  = Depends(RoleChecker(["users:write"]))
_del    = Depends(RoleChecker(["users:delete"]))


@router.get("/")
async def list_invitations(
    status: str | None = Query(None, description="Filter by status"),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    _: None = _read,
):
    """List all invitations within the current tenant, optionally filtered by status."""
    from sqlalchemy import select
    from app.models.role import Role
    from app.models.user import User
    
    items, total = await invitation_service.list_invitations(
        db, tenant_id=tenant_id, skip=skip, limit=limit, status=status
    )
    
    # Enrich invitations with role_name and invited_by_name
    enriched_items = []
    for invitation in items:
        invitation_dict = InvitationResponse.model_validate(invitation).model_dump()
        
        # Get role name
        if invitation.role_id:
            role_result = await db.execute(
                select(Role).where(
                    Role.id == invitation.role_id,
                    Role.tenant_id == tenant_id,
                    Role.is_deleted == False
                )
            )
            role = role_result.scalar_one_or_none()
            invitation_dict["role_name"] = role.name if role else None
        
        # Get invited_by user name
        if invitation.invited_by:
            user_result = await db.execute(
                select(User).where(
                    User.id == invitation.invited_by,
                    User.tenant_id == tenant_id,
                    User.is_deleted == False
                )
            )
            user = user_result.scalar_one_or_none()
            if user:
                invitation_dict["invited_by_name"] = f"{user.first_name} {user.last_name}".strip()
            else:
                invitation_dict["invited_by_name"] = None
        
        enriched_items.append(invitation_dict)
    
    return paginated(enriched_items, total=total, skip=skip, limit=limit)


@router.post("/", response_model=ApiResponse[InvitationResponse], status_code=status.HTTP_201_CREATED)
async def create_invitation(
    payload: InvitationCreate,
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    user_id: uuid.UUID = Depends(get_current_user_id),
    _: None = _write,
):
    """Create a new invitation."""
    invitation = await invitation_service.create_invitation(
        db, data=payload, tenant_id=tenant_id, invited_by=user_id
    )
    return ok(InvitationResponse.model_validate(invitation).model_dump())


@router.get("/{invitation_id}", response_model=ApiResponse[InvitationResponse])
async def get_invitation(
    invitation_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    _: None = _read,
):
    """Get an invitation by ID."""
    invitation = await invitation_service.get_invitation(db, invitation_id=invitation_id, tenant_id=tenant_id)
    return ok(InvitationResponse.model_validate(invitation).model_dump())


@router.post("/accept", response_model=ApiResponse[dict])
async def accept_invitation(
    payload: InvitationAccept,
    db: AsyncSession = Depends(get_db),
):
    """Accept an invitation and create a user account. No auth required."""
    user = await invitation_service.accept_invitation(db, data=payload)
    
    # Generate access token for auto-login
    from app.services.auth_service import create_tokens_for_user
    tokens = await create_tokens_for_user(user=user)
    
    return ok({
        "message": "Invitation accepted successfully", 
        "user_id": str(user.id),
        "access_token": tokens.get("access_token"),
        "refresh_token": tokens.get("refresh_token")
    })


@router.post("/resend", response_model=ApiResponse[InvitationResponse])
async def resend_invitation(
    payload: InvitationResend,
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    user_id: uuid.UUID = Depends(get_current_user_id),
    _: None = _write,
):
    """Resend an invitation with a new token."""
    invitation = await invitation_service.resend_invitation(
        db, invitation_id=payload.invitation_id, tenant_id=tenant_id, resent_by=user_id
    )
    return ok(InvitationResponse.model_validate(invitation).model_dump())


@router.post("/{invitation_id}/revoke", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_invitation(
    invitation_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    current_user_id: uuid.UUID = Depends(get_current_user_id),
    _: None = _write,
):
    """Revoke a pending invitation."""
    await invitation_service.revoke_invitation(
        db, invitation_id=invitation_id, tenant_id=tenant_id, revoked_by=current_user_id
    )


@router.delete("/{invitation_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_invitation(
    invitation_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    current_user_id: uuid.UUID = Depends(get_current_user_id),
    _: None = _del,
):
    """Soft-delete an invitation."""
    await invitation_service.delete_invitation(
        db, invitation_id=invitation_id, tenant_id=tenant_id, deleted_by=current_user_id
    )
