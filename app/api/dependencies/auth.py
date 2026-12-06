"""
Authentication dependencies — JWT validation + DB token-valid-after check + RBAC.

Every protected request goes through:
  1. JWT signature + expiry check (PyJWT)
  2. Token type guard (only access tokens allowed)
  3. DB-level token_valid_after check (handles logout and deactivation)
  4. RoleChecker — permission strings enforced per-route
"""
from __future__ import annotations

from datetime import datetime, timezone
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
import jwt
import uuid

from app.core.config import settings
from app.core.redis_client import is_token_blacklisted
from app.db.session import get_db
from app.models.role import Role
from app.models.user import User

oauth2_scheme = OAuth2PasswordBearer(tokenUrl=f"{settings.API_V1_STR}/auth/login")


async def get_current_user_token_payload(
    token: str = Depends(oauth2_scheme),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """
    Decode + validate Bearer token with full security checks:
    1. Signature + expiry via PyJWT
    2. Token type guard (access only)
    3. DB lookup to enforce token_valid_after (logout / deactivate)
    """
    try:
        payload = jwt.decode(token, settings.SECRET_KEY, algorithms=["HS256"])
    except jwt.ExpiredSignatureError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token has expired.",
        )
    except jwt.PyJWTError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Could not validate credentials.",
        )

    # Only access tokens are allowed on API routes
    if payload.get("type") != "access":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token type.",
        )

    jti = payload.get("jti")
    if jti and await is_token_blacklisted(jti):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token has been revoked. Please log in again.",
        )

    user_id_str = payload.get("sub")
    if not user_id_str:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Malformed token: missing sub.",
        )

    tenant_id_str = payload.get("tenant_id")
    if not tenant_id_str:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Tenant ID missing from token.",
        )

    # DB check: verify user is still active AND token was issued after token_valid_after
    result = await db.execute(
        select(User).where(
            User.id == uuid.UUID(user_id_str),
            User.tenant_id == uuid.UUID(tenant_id_str),
            User.is_deleted == False,
            User.is_active == True,
        )
    )
    user = result.scalar_one_or_none()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found or account deactivated.",
        )

    # token_valid_after: any token issued BEFORE this timestamp is rejected.
    # This handles: logout, password change, admin deactivation.
    token_iat = payload.get("iat")
    if user.token_valid_after and token_iat:
        # Make token_valid_after timezone-aware for comparison
        tva = user.token_valid_after
        if tva.tzinfo is None:
            tva = tva.replace(tzinfo=timezone.utc)
        if token_iat < tva.timestamp():
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Token has been revoked. Please log in again.",
            )

    return payload


async def get_current_tenant_id(payload: dict = Depends(get_current_user_token_payload)) -> uuid.UUID:
    tenant_id_str = payload.get("tenant_id")
    if not tenant_id_str:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Tenant ID missing from token.")
    return uuid.UUID(tenant_id_str)


async def get_current_user_id(payload: dict = Depends(get_current_user_token_payload)) -> uuid.UUID:
    user_id_str = payload.get("sub")
    if not user_id_str:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="User ID missing from token.")
    return uuid.UUID(user_id_str)


async def get_current_role_id(payload: dict = Depends(get_current_user_token_payload)) -> uuid.UUID:
    role_id_str = payload.get("role_id")
    if not role_id_str:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Role ID missing from token.")
    return uuid.UUID(role_id_str)


async def get_current_user(
    user_id: uuid.UUID = Depends(get_current_user_id),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    db: AsyncSession = Depends(get_db),
) -> User:
    from sqlalchemy.orm import joinedload
    stmt = (
        select(User)
        .options(joinedload(User.role))
        .where(User.id == user_id, User.tenant_id == tenant_id, User.is_deleted == False, User.is_active == True)
    )
    result = await db.execute(stmt)
    user = result.scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")
    return user


class RoleChecker:
    """
    RBAC dependency — enforces one or more permission strings on a route.
    """
    def __init__(self, required_permissions: list[str]):
        self.required_permissions = required_permissions

    async def __call__(
        self,
        role_id: uuid.UUID = Depends(get_current_role_id),
        tenant_id: uuid.UUID = Depends(get_current_tenant_id),
        user_id: uuid.UUID = Depends(get_current_user_id),
        db: AsyncSession = Depends(get_db),
    ):
        # User active check
        user_result = await db.execute(
            select(User).where(
                User.id == user_id, User.tenant_id == tenant_id, User.is_deleted == False, User.is_active == True
            )
        )
        if not user_result.scalar_one_or_none():
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="User not found or inactive.")

        # Role check
        result = await db.execute(
            select(Role).where(
                Role.id == role_id, Role.tenant_id == tenant_id, Role.is_deleted == False
            )
        )
        role = result.scalar_one_or_none()
        if not role:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Role not found.")

        # Permission check
        role_permissions: list = role.permissions or []
        for perm in self.required_permissions:
            if perm not in role_permissions:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail=f"Permission denied: '{perm}' is required.",
                )


async def get_tenant_by_api_key(
    api_key: str,
    db: AsyncSession = Depends(get_db),
) -> uuid.UUID:
    """
    Validate API key and return tenant ID for public webhook endpoints.
    Used for website form submissions without authentication.
    """
    from app.models.tenant import Tenant
    
    result = await db.execute(
        select(Tenant).where(
            Tenant.api_key == api_key,
            Tenant.is_deleted == False,
        )
    )
    tenant = result.scalar_one_or_none()
    
    if not tenant:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid API key.",
        )
    
    return tenant.id
