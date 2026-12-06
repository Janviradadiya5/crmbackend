"""
UserService — Business logic for user management within a tenant.
Composes GenericRepository. No raw SQLAlchemy in this layer.
"""
import uuid
import secrets
import logging
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.repository import GenericRepository
from app.models.user import User
from app.schemas.user import UserCreate, UserUpdate, ChangePasswordRequest
from app.core.security import get_password_hash, verify_password

logger = logging.getLogger(__name__)

user_repo = GenericRepository(User)

# Temporary password sent on invite (user must change on first login)
INVITE_PASSWORD_BYTES = 16


async def invite_user(
    db: AsyncSession,
    *,
    data: UserCreate,
    tenant_id: uuid.UUID,
    invited_by: uuid.UUID,
) -> dict:
    """
    Invite a new user to an existing tenant.
    Generates a secure temporary password. In production, this is emailed via TaskIQ.
    """
    # Global email uniqueness check
    existing = await db.execute(select(User.id).where(User.email == data.email))
    if existing.scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A user with this email already exists.",
        )

    temp_password = secrets.token_urlsafe(INVITE_PASSWORD_BYTES)

    user = await user_repo.create(
        db,
        obj_in={
            **data.model_dump(),
            "hashed_password": get_password_hash(temp_password),
            "is_active": True,
        },
        tenant_id=tenant_id,
        created_by=invited_by,
    )
    logger.info(f"User invited: {user.id} ({user.email}) by {invited_by} in tenant {tenant_id}")

    import asyncio
    from app.tasks.emails import send_email_direct
    from app.core.config import settings
    asyncio.create_task(send_email_direct(
        to_email=user.email,
        subject="Invitation to CRM Workspace",
        body=f"<p>You have been invited to join the CRM workspace. Your temporary password is: <b>{temp_password}</b></p>",
        tenant_id=str(tenant_id)
    ))
    
    response = {
        "user_id": str(user.id),
        "email": user.email,
        "message": "User invited successfully. Temporary password has been sent via email.",
    }
    
    # Only include temp password in development environment
    if settings.ENVIRONMENT != "production":
        response["_dev_temp_password"] = temp_password
    
    return response


async def list_users(
    db: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    skip: int = 0,
    limit: int = 50,
    is_active: bool | None = None,
    role_id: uuid.UUID | None = None,
    search: str | None = None,
) -> tuple[list[User], int]:
    """
    List users with optional filters and search.
    Filters: is_active, role_id
    Search: searches across first_name, last_name, email
    """
    from sqlalchemy import or_
    
    filters = {}
    if is_active is not None:
        filters["is_active"] = is_active
    if role_id:
        filters["role_id"] = role_id

    # Build search filter if provided
    search_filter = None
    if search:
        search_filter = or_(
            User.first_name.ilike(f"%{search}%"),
            User.last_name.ilike(f"%{search}%"),
            User.email.ilike(f"%{search}%"),
        )
    
    return await user_repo.list(
        db, 
        tenant_id=tenant_id, 
        skip=skip, 
        limit=limit, 
        filters=filters,
        search_filter=search_filter
    )


async def get_user(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    tenant_id: uuid.UUID,
) -> User:
    return await user_repo.get_or_404(db, id=user_id, tenant_id=tenant_id)


async def update_user(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    tenant_id: uuid.UUID,
    data: UserUpdate,
    updated_by: uuid.UUID,
    expected_version: int,
) -> User:
    return await user_repo.update(
        db,
        id=user_id,
        tenant_id=tenant_id,
        obj_in=data,
        updated_by=updated_by,
        expected_version=expected_version,
    )


async def deactivate_user(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    tenant_id: uuid.UUID,
    deactivated_by: uuid.UUID,
) -> User:
    """Disable a user account without deleting. They cannot log in but data is preserved."""
    # Prevent self-deactivation
    if user_id == deactivated_by:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You cannot deactivate your own account.",
        )
    # Set token_valid_after to invalidate all existing tokens
    return await user_repo.update(
        db,
        id=user_id,
        tenant_id=tenant_id,
        obj_in={
            "is_active": False,
            "token_valid_after": datetime.now(timezone.utc),
        },
        updated_by=deactivated_by,
    )


async def change_password(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    tenant_id: uuid.UUID,
    data: ChangePasswordRequest,
) -> dict:
    """Authenticated user changes their own password after verifying the current one."""
    user = await user_repo.get_or_404(db, id=user_id, tenant_id=tenant_id)

    if not verify_password(data.current_password, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Current password is incorrect.",
        )

    await user_repo.update(
        db,
        id=user_id,
        tenant_id=tenant_id,
        obj_in={
            "hashed_password": get_password_hash(data.new_password),
            "token_valid_after": datetime.now(timezone.utc),
        },
        updated_by=user_id,
    )
    return {"message": "Password changed successfully."}


async def forgot_password(db: AsyncSession, *, email: str) -> dict:
    """
    Issues a password reset token. Always returns a vague 200 to prevent email enumeration.
    In production, the token is sent via TaskIQ email job.
    """
    result = await db.execute(
        select(User).where(User.email == email, User.is_deleted == False, User.is_active == True)
    )
    user = result.scalar_one_or_none()

    if user:
        token = secrets.token_urlsafe(32)
        expires = datetime.now(timezone.utc) + timedelta(hours=1)
        user.reset_password_token = token
        user.reset_password_expires = expires
        await db.commit()
        logger.info(f"Password reset token issued for user {user.id}")
        import asyncio
        from app.tasks.emails import send_email_direct
        from app.core.config import settings
        logger.info(f"Attempting to dispatch email task to {user.email}")
        reset_link = f"{settings.FRONTEND_URL}/reset-password?token={token}"
        asyncio.create_task(send_email_direct(
            to_email=user.email,
            subject="Password Reset Request",
            body=(
                f"<p>You requested a password reset. Click the link below to reset your password:</p>"
                f"<p><a href='{reset_link}'>{reset_link}</a></p>"
                f"<p>This link will expire in 1 hour.</p>"
            ),
            tenant_id=str(user.tenant_id)
        ))
        logger.info(f"Email task dispatched successfully to {user.email}")

    # Always return the same response (prevent email enumeration)
    return {"message": "If an account exists with this email, a reset link has been sent."}


async def reset_password(db: AsyncSession, *, token: str, new_password: str) -> dict:
    """Validates the reset token and sets the new hashed password."""
    result = await db.execute(
        select(User).where(
            User.reset_password_token == token,
            User.is_deleted == False,
            User.is_active == True,
        )
    )
    user = result.scalar_one_or_none()

    if not user:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid or expired reset token.")

    now = datetime.now(timezone.utc)
    if user.reset_password_expires is None or user.reset_password_expires < now:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Reset token has expired.")

    user.hashed_password = get_password_hash(new_password)
    user.reset_password_token = None
    user.reset_password_expires = None
    await db.commit()
    logger.info(f"Password reset successful for user {user.id}")
    return {"message": "Password has been reset successfully. Please log in."}


async def get_login_history(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    tenant_id: uuid.UUID,
    skip: int = 0,
    limit: int = 50,
) -> list[dict]:
    """
    Return paginated login history for a user within the given tenant.
    Each entry contains ip_address, user_agent, and logged_in_at.
    """
    from app.models.login_history import LoginHistory

    result = await db.execute(
        select(LoginHistory)
        .where(
            LoginHistory.user_id == user_id,
            LoginHistory.tenant_id == tenant_id,
        )
        .order_by(LoginHistory.logged_in_at.desc())
        .offset(skip)
        .limit(limit)
    )
    rows = result.scalars().all()
    return [
        {
            "id": str(r.id),
            "ip_address": r.ip_address,
            "user_agent": r.user_agent,
            "logged_in_at": r.logged_in_at.isoformat() if r.logged_in_at else None,
        }
        for r in rows
    ]
