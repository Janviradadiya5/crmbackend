import uuid
import secrets
import logging
from datetime import datetime, timedelta, timezone
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from fastapi import HTTPException, status

from app.db.repository import GenericRepository
from app.models.invitation import Invitation, InvitationStatus
from app.models.role import Role
from app.models.user import User
from app.core.security import get_password_hash
from app.schemas.invitation import InvitationCreate, InvitationAccept

logger = logging.getLogger(__name__)
invitation_repo = GenericRepository(Invitation)


async def list_invitations(
    db: AsyncSession,
    tenant_id: uuid.UUID,
    skip: int = 0,
    limit: int = 50,
    status: str | None = None,
) -> tuple[list[Invitation], int]:
    """List invitations for a tenant, optionally filtered by status."""
    filters = {}
    if status:
        filters["status"] = status
    
    items, total = await invitation_repo.list(
        db,
        tenant_id=tenant_id,
        skip=skip,
        limit=limit,
        filters=filters,
    )
    return items, total


async def get_invitation(
    db: AsyncSession,
    invitation_id: uuid.UUID,
    tenant_id: uuid.UUID,
) -> Invitation:
    """Get an invitation by ID."""
    invitation = await invitation_repo.get(db, id=invitation_id, tenant_id=tenant_id)
    if not invitation:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Invitation not found"
        )
    return invitation


async def create_invitation(
    db: AsyncSession,
    *,
    data: InvitationCreate,
    tenant_id: uuid.UUID,
    invited_by: uuid.UUID,
) -> Invitation:
    """Create a new invitation."""
    # Validate role exists
    role_result = await db.execute(
        select(Role).where(
            Role.id == data.role_id,
            Role.tenant_id == tenant_id,
            Role.is_deleted == False
        )
    )
    role = role_result.scalar_one_or_none()
    if not role:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Role not found"
        )
    
    # Check if there's already a pending invitation for this email
    existing_result = await db.execute(
        select(Invitation).where(
            Invitation.email == data.email,
            Invitation.tenant_id == tenant_id,
            Invitation.status == InvitationStatus.PENDING,
            Invitation.is_deleted == False
        )
    )
    existing = existing_result.scalar_one_or_none()
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A pending invitation already exists for this email"
        )
    
    # Generate secure token
    token = secrets.token_urlsafe(32)
    
    # Calculate expiration
    expires_at = datetime.now(timezone.utc) + timedelta(days=data.expires_in_days)
    
    invitation = await invitation_repo.create(
        db,
        obj_in={
            "email": data.email,
            "role_id": data.role_id,
            "token": token,
            "status": InvitationStatus.PENDING,
            "expires_at": expires_at,
            "invited_by": invited_by,
        },
        tenant_id=tenant_id,
        created_by=invited_by,
    )
    
    # Send invitation email with secure token link
    try:
        import asyncio
        from app.tasks.emails import send_email_direct
        from app.core.config import settings
        invite_link = f"{settings.FRONTEND_URL}/accept-invitation?token={token}"
        asyncio.create_task(send_email_direct(
            to_email=data.email,
            subject="You've been invited to join the CRM workspace",
            body=(
                f"<p>You have been invited to join the CRM workspace.</p>"
                f"<p>Click the link below to accept your invitation:</p>"
                f"<p><a href='{invite_link}'>{invite_link}</a></p>"
                f"<p>This invitation expires in {data.expires_in_days} days.</p>"
            ),
            tenant_id=str(tenant_id),
        ))
    except Exception as exc:
        logger.warning(f"Failed to send invitation email to {data.email}: {exc}")

    logger.info(f"Invitation created for {data.email} with token {token}")
    
    return invitation


async def accept_invitation(
    db: AsyncSession,
    *,
    data: InvitationAccept,
) -> User:
    """Accept an invitation and create a user account."""
    # Find invitation by token
    result = await db.execute(
        select(Invitation).where(
            Invitation.token == data.token,
            Invitation.is_deleted == False
        )
    )
    invitation = result.scalar_one_or_none()
    
    if not invitation:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Invalid invitation token"
        )
    
    # Check if invitation is still valid
    if invitation.status != InvitationStatus.PENDING:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invitation is {invitation.status}"
        )
    
    if invitation.expires_at < datetime.now(timezone.utc):
        invitation.status = InvitationStatus.EXPIRED
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invitation has expired"
        )
    
    # Check if user with this email already exists
    user_result = await db.execute(
        select(User).where(
            User.email == invitation.email,
            User.is_deleted == False
        )
    )
    existing_user = user_result.scalar_one_or_none()
    
    if existing_user:
        # User already exists - update their details and mark invitation as accepted
        existing_user.hashed_password = get_password_hash(data.password)
        existing_user.first_name = data.first_name
        existing_user.last_name = data.last_name
        existing_user.role_id = invitation.role_id
        existing_user.is_active = True
        user = existing_user
        logger.info(f"Updated existing user {existing_user.id} for invitation acceptance")
    else:
        # Create new user account
        from app.db.repository import GenericRepository
        user_repo = GenericRepository(User)
        
        user = await user_repo.create(
            db,
            obj_in={
                "email": invitation.email,
                "hashed_password": get_password_hash(data.password),
                "first_name": data.first_name,
                "last_name": data.last_name,
                "role_id": invitation.role_id,
                "is_active": True,
            },
            tenant_id=invitation.tenant_id,
            created_by=invitation.invited_by,
        )
        logger.info(f"Created new user {user.id} for invitation acceptance")
    
    # Update invitation status
    invitation.status = InvitationStatus.ACCEPTED
    invitation.accepted_at = datetime.now(timezone.utc)
    invitation.accepted_by = user.id
    await db.commit()
    
    logger.info(f"Invitation accepted by {invitation.email}, user created: {user.id}")
    
    return user


async def resend_invitation(
    db: AsyncSession,
    *,
    invitation_id: uuid.UUID,
    tenant_id: uuid.UUID,
    resent_by: uuid.UUID,
) -> Invitation:
    """Resend an invitation with a new token and extended expiration."""
    invitation = await get_invitation(db, invitation_id=invitation_id, tenant_id=tenant_id)
    
    if invitation.status != InvitationStatus.PENDING:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Can only resend pending invitations"
        )
    
    # Generate new token
    new_token = secrets.token_urlsafe(32)
    
    # Extend expiration by 7 days from now
    new_expires_at = datetime.now(timezone.utc) + timedelta(days=7)
    
    invitation = await invitation_repo.update(
        db,
        id=invitation_id,
        tenant_id=tenant_id,
        obj_in={
            "token": new_token,
            "expires_at": new_expires_at,
        },
        updated_by=resent_by,
        skip_version_check=True,  # Skip version check for internal update
    )
    
    # Re-send invitation email with new token
    try:
        import asyncio
        from app.tasks.emails import send_email_direct
        from app.core.config import settings
        invite_link = f"{settings.FRONTEND_URL}/accept-invitation?token={new_token}"
        asyncio.create_task(send_email_direct(
            to_email=invitation.email,
            subject="Your CRM workspace invitation has been resent",
            body=(
                f"<p>Your invitation to join the CRM workspace has been refreshed.</p>"
                f"<p>Click the link below to accept your invitation:</p>"
                f"<p><a href='{invite_link}'>{invite_link}</a></p>"
                f"<p>This invitation expires in 7 days.</p>"
            ),
            tenant_id=str(invitation.tenant_id),
        ))
    except Exception as exc:
        logger.warning(f"Failed to resend invitation email to {invitation.email}: {exc}")

    logger.info(f"Invitation resent for {invitation.email} with new token {new_token}")
    
    return invitation


async def revoke_invitation(
    db: AsyncSession,
    *,
    invitation_id: uuid.UUID,
    tenant_id: uuid.UUID,
    revoked_by: uuid.UUID,
) -> None:
    """Revoke an invitation."""
    invitation = await get_invitation(db, invitation_id=invitation_id, tenant_id=tenant_id)
    
    if invitation.status != InvitationStatus.PENDING:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Can only revoke pending invitations"
        )
    
    invitation = await invitation_repo.update(
        db,
        id=invitation_id,
        tenant_id=tenant_id,
        obj_in={
            "status": InvitationStatus.REVOKED,
        },
        updated_by=revoked_by,
        skip_version_check=True,
    )
    
    logger.info(f"Invitation revoked for {invitation.email}")


async def delete_invitation(
    db: AsyncSession,
    *,
    invitation_id: uuid.UUID,
    tenant_id: uuid.UUID,
    deleted_by: uuid.UUID,
) -> None:
    """Soft-delete an invitation."""
    await invitation_repo.soft_delete(
        db,
        id=invitation_id,
        tenant_id=tenant_id,
        deleted_by=deleted_by,
    )
