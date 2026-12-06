"""
AuthService — JWT token management with:
  - Refresh token ROTATION (each /refresh issues new access + new refresh,
    and the old refresh token is immediately blacklisted in Redis)
  - Redis token BLACKLIST (logout, deactivate, and token rotation all
    invalidate the old token's jti within its remaining TTL)
  - 2FA via TOTP (pyotp)
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from fastapi import HTTPException, status
import jwt
import logging

from app.models.user import User
from app.core.security import verify_password
from app.core.config import settings
from app.core.redis_client import blacklist_token, is_token_blacklisted

logger = logging.getLogger(__name__)

ALGORITHM = "HS256"
ACCESS_TOKEN_TYPE = "access"
REFRESH_TOKEN_TYPE = "refresh"
TEMP_2FA_TOKEN_TYPE = "temp_2fa"


# ── Token builders ─────────────────────────────────────────────────────────────

def _build_token(
    user: User,
    token_type: str,
    expires_delta: timedelta,
) -> str:
    """Build a signed JWT with a unique jti for blacklisting support."""
    now = datetime.now(timezone.utc)
    expire = now + expires_delta
    payload = {
        "sub": str(user.id),
        "tenant_id": str(user.tenant_id),
        "role_id": str(user.role_id),
        "type": token_type,
        "jti": str(uuid.uuid4()),   # Unique token ID — used by the blacklist
        "iat": int(now.timestamp()),
        "exp": int(expire.timestamp()),
    }
    return jwt.encode(payload, settings.SECRET_KEY, algorithm=ALGORITHM)


def _remaining_ttl(exp_timestamp: int) -> int:
    """Return seconds until a token expires (0 if already expired)."""
    now = int(datetime.now(timezone.utc).timestamp())
    return max(0, exp_timestamp - now)


# ── Public auth functions ──────────────────────────────────────────────────────

async def authenticate_user(db: AsyncSession, email: str, password: str) -> dict | User | None:
    """
    Verify email + password.
    Returns:
      - None            → wrong credentials
      - dict            → 2FA required (temp token included)
      - User instance   → ready to issue full tokens
    """
    result = await db.execute(
        select(User).where(
            User.email == email,
            User.is_deleted == False,
            User.is_active == True,
        )
    )
    user = result.scalar_one_or_none()
    if not user or not verify_password(password, user.hashed_password):
        return None

    if user.two_factor_enabled:
        temp_token = _build_token(
            user=user,
            token_type=TEMP_2FA_TOKEN_TYPE,
            expires_delta=timedelta(minutes=5),
        )
        return {
            "requires_2fa": True,
            "temp_token": temp_token,
            "user_id": str(user.id),
        }

    return user


async def create_tokens_for_user(user: User) -> dict:
    """Issue a fresh access + refresh token pair."""
    access_token = _build_token(
        user=user,
        token_type=ACCESS_TOKEN_TYPE,
        expires_delta=timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES),
    )
    refresh_token = _build_token(
        user=user,
        token_type=REFRESH_TOKEN_TYPE,
        expires_delta=timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS),
    )
    return {
        "access_token": access_token,
        "refresh_token": refresh_token,
        "token_type": "bearer",
    }


async def refresh_access_token(db: AsyncSession, refresh_token: str) -> dict:
    """
    Rotate refresh tokens:
    1. Validate the incoming refresh token (type + blacklist check).
    2. Re-fetch user to ensure they are still active.
    3. Blacklist the incoming refresh token (one-time use).
    4. Issue a brand new access + refresh token pair.

    This means a stolen refresh token can only be used once before it is
    invalidated by the legitimate user's next refresh call.
    """
    try:
        payload = jwt.decode(refresh_token, settings.SECRET_KEY, algorithms=[ALGORITHM])
    except jwt.ExpiredSignatureError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh token has expired.",
        )
    except jwt.PyJWTError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid refresh token.",
        )

    if payload.get("type") != REFRESH_TOKEN_TYPE:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token type.",
        )

    jti = payload.get("jti")
    if not jti:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Malformed token (missing jti).",
        )

    # Blacklist check — reject already-used or explicitly revoked tokens
    if await is_token_blacklisted(jti):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh token has already been used or revoked. Please log in again.",
        )

    user_id_str = payload.get("sub")
    if not user_id_str:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Malformed token (missing sub).",
        )

    tenant_id_str = payload.get("tenant_id")
    if not tenant_id_str:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Malformed token (missing tenant_id).",
        )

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

    token_iat = payload.get("iat")
    if user.token_valid_after and token_iat:
        tva = user.token_valid_after
        if tva.tzinfo is None:
            tva = tva.replace(tzinfo=timezone.utc)
        if token_iat < tva.timestamp():
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Token has been revoked. Please log in again.",
            )

    # ── ROTATE: blacklist the current refresh token immediately ──
    ttl = _remaining_ttl(payload.get("exp", 0))
    await blacklist_token(jti, ttl_seconds=ttl)

    # Issue fresh token pair
    return await create_tokens_for_user(user=user)


async def revoke_token(token: str) -> None:
    """
    Explicitly blacklist a token (used by logout).
    Works for both access and refresh tokens.
    """
    try:
        payload = jwt.decode(
            token,
            settings.SECRET_KEY,
            algorithms=[ALGORITHM],
            options={"verify_exp": False},  # Accept expired tokens on logout
        )
        jti = payload.get("jti")
        if jti:
            ttl = _remaining_ttl(payload.get("exp", 0))
            await blacklist_token(jti, ttl_seconds=max(ttl, 1))
    except jwt.PyJWTError:
        pass  # Malformed token — nothing to blacklist


# ── Two-Factor Authentication ──────────────────────────────────────────────────

async def setup_totp(db: AsyncSession, *, user_id: uuid.UUID, tenant_id: uuid.UUID) -> dict:
    """
    Generate a TOTP secret and store it (unactivated).
    2FA is only active after the user calls verify_totp_and_login with a valid code.
    """
    try:
        import pyotp
    except ImportError:
        raise HTTPException(
            status_code=status.HTTP_501_NOT_IMPLEMENTED,
            detail="2FA requires pyotp. Install: pip install pyotp",
        )

    result = await db.execute(
        select(User).where(
            User.id == user_id,
            User.tenant_id == tenant_id,
            User.is_deleted == False,
        )
    )
    user = result.scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")

    secret = pyotp.random_base32()
    totp = pyotp.TOTP(secret)
    provisioning_uri = totp.provisioning_uri(
        name=user.email,
        issuer_name=settings.PROJECT_NAME,
    )

    user.two_factor_secret = secret  # Store but not yet activated
    await db.commit()
    logger.info(f"TOTP setup initiated for user {user_id}")
    return {"totp_secret": secret, "provisioning_uri": provisioning_uri}


async def verify_totp_and_login(
    db: AsyncSession,
    *,
    temp_token: str,
    totp_code: str,
) -> dict:
    """
    Complete the 2FA login flow:
    1. Validate the temp_2fa token (also accepts access token for first-time activation).
    2. Verify the TOTP code.
    3. On success, issue full access + refresh tokens.
    """
    try:
        import pyotp
    except ImportError:
        raise HTTPException(
            status_code=status.HTTP_501_NOT_IMPLEMENTED,
            detail="2FA requires pyotp. Install: pip install pyotp",
        )

    try:
        payload = jwt.decode(temp_token, settings.SECRET_KEY, algorithms=[ALGORITHM])
    except jwt.ExpiredSignatureError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="2FA session expired. Please log in again.",
        )
    except jwt.PyJWTError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid 2FA token.",
        )

    token_type = payload.get("type")
    if token_type not in (TEMP_2FA_TOKEN_TYPE, ACCESS_TOKEN_TYPE):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token type for 2FA verification.",
        )

    # Check blacklist on the temp token too
    jti = payload.get("jti")
    if jti and await is_token_blacklisted(jti):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="2FA token has been revoked.",
        )

    user_id_str = payload.get("sub")
    if not user_id_str:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Malformed token.")

    result = await db.execute(
        select(User).where(
            User.id == uuid.UUID(user_id_str),
            User.is_deleted == False,
            User.is_active == True,
        )
    )
    user = result.scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found.")

    if not user.two_factor_secret:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="2FA not set up. Call /auth/2fa/setup first.",
        )

    totp = pyotp.TOTP(user.two_factor_secret)
    if not totp.verify(totp_code, valid_window=1):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid 2FA code.",
        )

    # Activate 2FA on first successful verify
    if not user.two_factor_enabled:
        user.two_factor_enabled = True
        await db.commit()
        logger.info(f"2FA activated for user {user.id}")

    # Invalidate the temp token
    if jti:
        ttl = _remaining_ttl(payload.get("exp", 0))
        await blacklist_token(jti, ttl_seconds=max(ttl, 1))

    return await create_tokens_for_user(user=user)


async def disable_totp(db: AsyncSession, *, user_id: uuid.UUID, tenant_id: uuid.UUID) -> dict:
    """Disable 2FA for a user."""
    result = await db.execute(
        select(User).where(
            User.id == user_id,
            User.tenant_id == tenant_id,
            User.is_deleted == False,
        )
    )
    user = result.scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")

    if not user.two_factor_enabled:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="2FA is not enabled for this account.",
        )

    user.two_factor_enabled = False
    user.two_factor_secret = None
    await db.commit()
    logger.info(f"2FA disabled for user {user_id}")
    return {"message": "Two-factor authentication disabled."}
