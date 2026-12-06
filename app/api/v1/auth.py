"""
Auth routes — rate-limited login/register/forgot-password, 2FA, token refresh, logout.

Rate limits (per IP):
  POST /register        → 5/minute
  POST /login           → 10/minute   (brute-force protection)
  POST /forgot-password → 5/minute    (prevent enumeration abuse)
"""
from app.core.responses import ok, ApiResponse
from app.core.rate_limit import limiter, RateLimits
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import JSONResponse
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
import uuid

from app.db.session import get_db
from app.schemas.auth import Token, AccessToken, RefreshRequest, TwoFactorSetupResponse, TwoFactorVerifyRequest
from app.schemas.tenant import TenantCreate
from app.schemas.user import (
    UserResponse, ChangePasswordRequest,
    ForgotPasswordRequest, ResetPasswordRequest,
)
from app.services.auth_service import (
    authenticate_user, create_tokens_for_user, refresh_access_token,
    setup_totp, verify_totp_and_login, disable_totp,
    revoke_token,
)
from app.services.tenant_service import register_new_tenant
from app.services.user_service import change_password, forgot_password, reset_password
from app.api.dependencies.auth import get_current_user_id, get_current_tenant_id, oauth2_scheme
from app.models.user import User
from app.core.config import settings

router = APIRouter(prefix="/auth", tags=["Authentication"])


# ── Registration ──────────────────────────────────────────────────────────────

@router.post("/register", response_model=ApiResponse[dict], status_code=status.HTTP_201_CREATED)
@limiter.limit(RateLimits.REGISTER)
async def register_tenant(
    request: Request,
    payload: TenantCreate,
    db: AsyncSession = Depends(get_db),
):
    """
    Self-serve SaaS onboarding.
    Creates Tenant + 4 default Roles + Admin User atomically.
    Rate-limited: 5/minute per IP.
    """
    res = await register_new_tenant(db=db, data=payload)
    return ok(res)


# ── Login ─────────────────────────────────────────────────────────────────────

@router.post("/login", response_model=Token)
@limiter.limit(RateLimits.LOGIN)
async def login(
    request: Request,
    form_data: OAuth2PasswordRequestForm = Depends(),
    db: AsyncSession = Depends(get_db),
):
    """
    OAuth2 password flow.
    Returns access (8h) + refresh (30d) JWT tokens.
    If 2FA enabled → HTTP 202 with temp_token.
    Rate-limited: 10/minute per IP (brute-force protection).
    """
    user = await authenticate_user(db=db, email=form_data.username, password=form_data.password)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if isinstance(user, dict) and user.get("requires_2fa"):
        return JSONResponse(status_code=status.HTTP_202_ACCEPTED, content=ok(user))

    # Track login: set is_online + write LoginHistory
    await _record_login(db, user, request)

    tokens = await create_tokens_for_user(user=user)

    # Set refresh token as HttpOnly cookie (rotating refresh tokens flow)
    refresh = tokens.get("refresh_token")
    access = tokens.get("access_token")
    payload = {"access_token": access, "refresh_token": refresh, "token_type": "bearer"}
    # Use JSONResponse so we can set cookies while returning JSON content
    resp = JSONResponse(content=payload, status_code=status.HTTP_200_OK)
    # Cookie attributes
    secure_flag = settings.ENVIRONMENT == "production"
    max_age = settings.REFRESH_TOKEN_EXPIRE_DAYS * 24 * 3600
    resp.set_cookie(
        key="crm_refresh_token",
        value=refresh,
        httponly=True,
        secure=secure_flag,
        samesite="lax",
        max_age=max_age,
        path="/",
    )
    return resp


async def _record_login(db, user, request: Request) -> None:
    """Set is_online=True and write a LoginHistory record."""
    import logging
    from datetime import datetime, timezone
    _log = logging.getLogger(__name__)

    user.is_online = True
    user.token_valid_after = None   # clear any previous invalidation on fresh login

    # Write login history — errors are logged but never break the login flow
    try:
        from app.models.login_history import LoginHistory
        ip = request.client.host if request.client else "unknown"
        ua = request.headers.get("user-agent", "")
        history = LoginHistory(
            tenant_id=user.tenant_id,
            created_by=user.id,
            user_id=user.id,
            ip_address=ip[:45],
            user_agent=ua[:500],
            logged_in_at=datetime.now(timezone.utc),
        )
        db.add(history)
    except Exception as exc:
        # Log the real error so it surfaces in worker/app logs — silent swallow masked bugs
        _log.warning(f"[LOGIN_HISTORY] Failed to record login history for user {user.id}: {exc}")

    await db.commit()


# ── Token Refresh ─────────────────────────────────────────────────────────────

@router.post("/refresh", response_model=Token)
async def refresh(
    request: Request,
    body: RefreshRequest | None = None,
    db: AsyncSession = Depends(get_db),
):
    """Exchange a valid refresh token (read from HttpOnly cookie or JSON body) for a new access token and rotated refresh token.
    The refresh cookie name is `crm_refresh_token`.
    For backward compatibility this endpoint also accepts `{ refresh_token }` in JSON and will include the rotated
    `refresh_token` value in the JSON response when a body value was provided (legacy clients/tests).
    """
    refresh_token = None
    used_body = False
    if body and getattr(body, 'refresh_token', None):
        refresh_token = body.refresh_token
        used_body = True

    if not refresh_token:
        refresh_token = request.cookies.get("crm_refresh_token")

    if not refresh_token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="No refresh token provided")

    tokens = await refresh_access_token(db=db, refresh_token=refresh_token)

    # Rotate refresh token cookie
    refresh = tokens.get("refresh_token")
    access = tokens.get("access_token")
    secure_flag = settings.ENVIRONMENT == "production"
    max_age = settings.REFRESH_TOKEN_EXPIRE_DAYS * 24 * 3600

    # Include rotated refresh_token in JSON for backward compatibility (tests/legacy clients).
    payload = {"access_token": access, "token_type": "bearer"}
    if used_body:
        payload["refresh_token"] = refresh
    else:
        # Also include refresh_token to ease rollouts; frontend should prefer HttpOnly cookie.
        payload["refresh_token"] = refresh

    resp = JSONResponse(content=payload, status_code=status.HTTP_200_OK)
    resp.set_cookie(
        key="crm_refresh_token",
        value=refresh,
        httponly=True,
        secure=secure_flag,
        samesite="lax",
        max_age=max_age,
        path="/",
    )
    return resp


# ── Logout ────────────────────────────────────────────────────────────────────

@router.post("/logout", response_model=ApiResponse[dict])
async def logout(
    request: Request,
    body: RefreshRequest | None = None,
    token: str = Depends(oauth2_scheme),
    db: AsyncSession = Depends(get_db),
    user_id: uuid.UUID = Depends(get_current_user_id),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
):
    """
    Invalidate all tokens by setting token_valid_after.
    Sets is_online=False.
    """
    from datetime import datetime, timezone
    result = await db.execute(
        select(User).where(
            User.id == user_id, User.tenant_id == tenant_id, User.is_deleted == False,
        )
    )
    user = result.scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")

    user.token_valid_after = datetime.now(timezone.utc)
    user.is_online = False
    await db.commit()
    # Revoke access token (from Authorization header)
    await revoke_token(token)


    # Revoke refresh token from cookie if present
    refresh_from_cookie = request.cookies.get("crm_refresh_token")
    if refresh_from_cookie:
        await revoke_token(refresh_from_cookie)

    # If client supplied refresh token in body we also revoke it (backwards-compatible)
    refresh_from_body = body.refresh_token if body and getattr(body, 'refresh_token', None) else None
    if refresh_from_body:
        await revoke_token(refresh_from_body)

    # Clear cookie by setting empty value and max_age=0
    resp = JSONResponse(content=ok({"message": "Logged out successfully"}), status_code=status.HTTP_200_OK)
    resp.set_cookie(key="crm_refresh_token", value="", httponly=True, secure=(settings.ENVIRONMENT == "production"), samesite="lax", max_age=0, path="/")
    return resp


# ── Two-Factor Authentication ─────────────────────────────────────────────────

@router.post("/2fa/setup", response_model=ApiResponse[TwoFactorSetupResponse])
async def setup_2fa(
    db: AsyncSession = Depends(get_db),
    user_id: uuid.UUID = Depends(get_current_user_id),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
):
    result = await setup_totp(db=db, user_id=user_id, tenant_id=tenant_id)
    return ok(TwoFactorSetupResponse(**result))


@router.post("/2fa/verify", response_model=Token)
async def verify_2fa(
    tfa_payload: TwoFactorVerifyRequest,
    db: AsyncSession = Depends(get_db),
):
    tokens = await verify_totp_and_login(
        db=db, temp_token=tfa_payload.temp_token, totp_code=tfa_payload.totp_code,
    )

    refresh = tokens.get("refresh_token")
    access  = tokens.get("access_token")
    secure_flag = settings.ENVIRONMENT == "production"
    max_age = settings.REFRESH_TOKEN_EXPIRE_DAYS * 24 * 3600

    resp_body = {"access_token": access, "refresh_token": refresh, "token_type": "bearer"}
    resp = JSONResponse(content=resp_body, status_code=status.HTTP_200_OK)
    resp.set_cookie(
        key="crm_refresh_token",
        value=refresh,
        httponly=True,
        secure=secure_flag,
        samesite="lax",
        max_age=max_age,
        path="/",
    )
    return resp


@router.delete("/2fa/disable", response_model=ApiResponse[dict])
async def disable_2fa(
    db: AsyncSession = Depends(get_db),
    user_id: uuid.UUID = Depends(get_current_user_id),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
):
    result = await disable_totp(db=db, user_id=user_id, tenant_id=tenant_id)
    return ok(result)


# ── Current User ──────────────────────────────────────────────────────────────

@router.get("/me", response_model=ApiResponse[UserResponse])
async def get_me(
    db: AsyncSession = Depends(get_db),
    user_id: uuid.UUID = Depends(get_current_user_id),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
):
    result = await db.execute(
        select(User).where(
            User.id == user_id, User.tenant_id == tenant_id, User.is_deleted == False,
        )
    )
    user = result.scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    
    # Populate permissions from user's role
    user_dict = UserResponse.model_validate(user).model_dump()
    if user.role_id:
        from app.models.role import Role
        role_result = await db.execute(
            select(Role).where(Role.id == user.role_id, Role.tenant_id == tenant_id, Role.is_deleted == False)
        )
        role = role_result.scalar_one_or_none()
        if role:
            user_dict["permissions"] = role.permissions if role.permissions else []
            user_dict["role_name"] = role.name
        else:
            user_dict["permissions"] = []
            user_dict["role_name"] = None
    else:
        user_dict["permissions"] = []
        user_dict["role_name"] = None
    
    return ok(user_dict)


# ── Refresh Permissions ─────────────────────────────────────────────────────────

@router.get("/refresh-permissions", response_model=ApiResponse[UserResponse])
async def refresh_permissions(
    db: AsyncSession = Depends(get_db),
    user_id: uuid.UUID = Depends(get_current_user_id),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
):
    """
    Refresh user permissions from their current role.
    Called when admin changes role/permissions and user needs updated permissions without logout.
    """
    result = await db.execute(
        select(User).where(
            User.id == user_id, User.tenant_id == tenant_id, User.is_deleted == False,
        )
    )
    user = result.scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    
    # Populate permissions from user's role (refresh from database)
    user_dict = UserResponse.model_validate(user).model_dump()
    if user.role_id:
        from app.models.role import Role
        role_result = await db.execute(
            select(Role).where(Role.id == user.role_id, Role.tenant_id == tenant_id, Role.is_deleted == False)
        )
        role = role_result.scalar_one_or_none()
        if role and role.permissions:
            user_dict["permissions"] = role.permissions
        else:
            user_dict["permissions"] = []
    else:
        user_dict["permissions"] = []
    
    return ok(user_dict)


# ── Password Management ───────────────────────────────────────────────────────

@router.put("/change-password", response_model=ApiResponse[dict])
async def change_my_password(
    payload: ChangePasswordRequest,
    db: AsyncSession = Depends(get_db),
    user_id: uuid.UUID = Depends(get_current_user_id),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
):
    res = await change_password(db=db, user_id=user_id, tenant_id=tenant_id, data=payload)
    return ok(res)


@router.post("/forgot-password", response_model=ApiResponse[dict])
@limiter.limit(RateLimits.FORGOT_PASSWORD)
async def forgot_my_password(
    request: Request,
    payload: ForgotPasswordRequest,
    db: AsyncSession = Depends(get_db),
):
    """
    Request a password reset link.
    Always returns 200 regardless of whether the email exists (no enumeration).
    Rate-limited: 5/minute per IP.
    """
    res = await forgot_password(db=db, email=payload.email)
    return ok(res)


@router.post("/reset-password", response_model=ApiResponse[dict])
async def reset_my_password(
    payload: ResetPasswordRequest,
    db: AsyncSession = Depends(get_db),
):
    res = await reset_password(db=db, token=payload.token, new_password=payload.new_password)
    return ok(res)
