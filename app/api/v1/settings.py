from fastapi import APIRouter, Depends, Query, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
import uuid
import secrets
import smtplib
from email.message import EmailMessage
from typing import Any

from app.db.session import get_db
from app.api.dependencies.auth import get_current_user_id, get_current_tenant_id, RoleChecker
from app.schemas.tenant_settings import TenantSettingsUpdate, TenantSettingsResponse
from app.services import tenant_settings_service
from app.core.responses import ok
from app.models.tenant import Tenant

router = APIRouter(prefix="/settings", tags=["Tenant Settings"])

_read  = Depends(RoleChecker(["settings:read"]))
_write = Depends(RoleChecker(["settings:write"]))


@router.get("/")
async def get_settings(
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    user_id: uuid.UUID = Depends(get_current_user_id),
    _: None = _read,
):
    """Get or initialize settings for the current tenant."""
    settings = await tenant_settings_service.get_or_create_settings(
        db, tenant_id=tenant_id, user_id=user_id
    )
    return ok(TenantSettingsResponse.model_validate(settings).model_dump())


@router.put("/")
async def update_settings(
    payload: TenantSettingsUpdate,
    expected_version: int = Query(..., description="Optimistic lock version"),
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    user_id: uuid.UUID = Depends(get_current_user_id),
    _: None = _write,
):
    """Update tenant settings (branding, currency, SMTP config, etc.)."""
    current = await tenant_settings_service.get_or_create_settings(
        db, tenant_id=tenant_id, user_id=user_id
    )
    updated = await tenant_settings_service.update_settings(
        db, settings=current, data=payload,
        tenant_id=tenant_id, user_id=user_id,
        expected_version=expected_version,
    )
    return ok(TenantSettingsResponse.model_validate(updated).model_dump(), "Settings updated.")


@router.get("/api-key")
async def get_api_key(
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    _: None = _read,
):
    """Get the current API key for the tenant."""
    result = await db.execute(
        select(Tenant).where(Tenant.id == tenant_id)
    )
    tenant = result.scalar_one_or_none()
    
    if not tenant:
        raise HTTPException(status_code=404, detail="Tenant not found")
    
    if not tenant.api_key:
        # Generate API key if it doesn't exist
        tenant.api_key = secrets.token_urlsafe(32)
        await db.commit()
    
    return ok({"api_key": tenant.api_key})


@router.post("/api-key/regenerate")
async def regenerate_api_key(
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    _: None = _write,
):
    """Regenerate the API key for the tenant. Invalidates the old key immediately."""
    new_api_key = secrets.token_urlsafe(32)
    
    result = await db.execute(
        select(Tenant).where(Tenant.id == tenant_id)
    )
    tenant = result.scalar_one_or_none()
    
    if tenant:
        tenant.api_key = new_api_key
        await db.commit()
    
    return ok({"api_key": new_api_key}, "API key regenerated successfully")


@router.post("/test-smtp")
async def test_smtp(
    config: dict[str, Any],
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    _: None = _write,
):
    """Test SMTP configuration by sending a test email."""
    try:
        host = config.get('host')
        port = config.get('port', 587)
        user = config.get('user')
        password = config.get('password')
        from_email = config.get('from_email')
        tls = config.get('tls', True)

        if not all([host, user, from_email]):
            return ok({"success": False, "message": "Missing required SMTP fields: host, user, from_email"}, "SMTP test failed")

        # If password is masked placeholder, get the real password from settings
        if password == '••••••••':
            settings = await tenant_settings_service.get_or_create_settings(
                db, tenant_id=tenant_id, user_id=uuid.UUID(int=0)  # dummy user_id
            )
            if settings.smtp_config and settings.smtp_config.get('password'):
                password = settings.smtp_config['password']
            else:
                return ok({"success": False, "message": "No existing password found. Please enter a new password."}, "SMTP test failed")

        # Create test email
        msg = EmailMessage()
        msg['Subject'] = 'CRM SMTP Test Email'
        msg['From'] = from_email
        msg['To'] = from_email
        msg.set_content('This is a test email from your CRM system. Your SMTP configuration is working correctly.')

        # Send email
        if tls:
            server = smtplib.SMTP(host, port)
            server.starttls()
        else:
            server = smtplib.SMTP(host, port)

        server.login(user, password)
        server.send_message(msg)
        server.quit()

        return ok({"success": True, "message": "Test email sent successfully"}, "SMTP test successful")

    except smtplib.SMTPAuthenticationError:
        return ok({"success": False, "message": "SMTP authentication failed. Check username and password."}, "SMTP test failed")
    except smtplib.SMTPConnectError:
        return ok({"success": False, "message": "Could not connect to SMTP server. Check host and port."}, "SMTP test failed")
    except Exception as e:
        return ok({"success": False, "message": f"SMTP test failed: {str(e)}"}, "SMTP test failed")
