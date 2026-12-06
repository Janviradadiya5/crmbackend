"""Email Service — Templates CRUD, send email, message tracking, OAuth2 integration."""
import uuid
import logging
import secrets
from urllib.parse import urlencode
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from fastapi import HTTPException, status
from datetime import datetime, timezone
from jinja2 import Template

from app.db.repository import GenericRepository
from app.models.email import EmailTemplate, EmailAccount, EmailMessage, EmailTrackingEvent
from app.schemas.email import EmailTemplateCreate, EmailTemplateUpdate, SendEmailRequest
from app.tasks.emails import send_email_task
from app.core.config import settings
from app.services import quotation_service  # noqa: E402 — needed for PDF attachment generation

logger = logging.getLogger(__name__)

template_repo = GenericRepository(EmailTemplate)
message_repo = GenericRepository(EmailMessage)
account_repo = GenericRepository(EmailAccount)
tracking_repo = GenericRepository(EmailTrackingEvent)


# ── Template CRUD ─────────────────────────────────────────────────────────────

async def create_template(
    db: AsyncSession,
    tenant_id: uuid.UUID,
    data: EmailTemplateCreate,
    *,
    created_by: uuid.UUID,
) -> EmailTemplate:
    return await template_repo.create(
        db,
        obj_in={"name": data.name, "subject": data.subject, "body_html": data.body_html},
        tenant_id=tenant_id,
        created_by=created_by,
    )


async def list_templates(
    db: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    skip: int = 0,
    limit: int = 50,
) -> tuple[list[EmailTemplate], int]:
    return await template_repo.list(
        db, tenant_id=tenant_id, skip=skip, limit=limit,
        order_by=EmailTemplate.created_at.desc(),
    )


async def get_template(
    db: AsyncSession,
    tenant_id: uuid.UUID,
    template_id: uuid.UUID,
) -> EmailTemplate:
    return await template_repo.get_or_404(db, id=template_id, tenant_id=tenant_id)


async def update_template(
    db: AsyncSession,
    tenant_id: uuid.UUID,
    template_id: uuid.UUID,
    data: EmailTemplateUpdate,
    *,
    updated_by: uuid.UUID,
    expected_version: int,
) -> EmailTemplate:
    obj_in = data.model_dump(exclude_unset=True)
    return await template_repo.update(
        db,
        id=template_id,
        tenant_id=tenant_id,
        obj_in=obj_in,
        updated_by=updated_by,
        expected_version=expected_version,
    )


async def delete_template(
    db: AsyncSession,
    tenant_id: uuid.UUID,
    template_id: uuid.UUID,
    *,
    deleted_by: uuid.UUID,
) -> bool:
    return await template_repo.soft_delete(
        db, id=template_id, tenant_id=tenant_id, deleted_by=deleted_by
    )


# ── Send Email ────────────────────────────────────────────────────────────────

async def send_email(
    db: AsyncSession,
    tenant_id: uuid.UUID,
    data: SendEmailRequest,
) -> EmailMessage:
    """
    Send an email:
    1. Look up the tenant's primary OAuth2 email account for from_email.
       Falls back to the global SMTP_FROM_EMAIL from settings if none configured.
    2. Optionally render a Jinja2 template with provided vars.
    3. Persist an EmailMessage record (audit trail).
    4. Dispatch to the TaskIQ background job (SMTP send).
    """
    # Try tenant's primary OAuth2 email account first
    result = await db.execute(
        select(EmailAccount).where(
            EmailAccount.tenant_id == tenant_id,
            EmailAccount.is_deleted == False,
            EmailAccount.is_primary == True,
        )
    )
    email_account = result.scalar_one_or_none()

    if email_account:
        from_email = email_account.email_address
    elif settings.SMTP_FROM_EMAIL:
        # Fallback: use the global SMTP sender configured in TenantSettings / .env.
        # This allows email delivery even before a Gmail/Outlook account is connected,
        # as long as SMTP_HOST + SMTP_USER + SMTP_PASSWORD are set.
        from_email = settings.SMTP_FROM_EMAIL
        logger.info(
            f"[EMAIL] No primary OAuth2 account for tenant {tenant_id} — "
            f"falling back to SMTP_FROM_EMAIL ({from_email})"
        )
    else:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "No email sender configured for this tenant. "
                "Either connect a Gmail/Outlook account via OAuth2, "
                "or set SMTP_FROM_EMAIL in the environment."
            ),
        )

    # Render template if template_id is provided
    body_html = data.body_html
    if data.template_id:
        tpl_result = await db.execute(
            select(EmailTemplate).where(
                EmailTemplate.id == data.template_id,
                EmailTemplate.tenant_id == tenant_id,
                EmailTemplate.is_deleted == False,
            )
        )
        template = tpl_result.scalar_one_or_none()
        if template:
            vars_ctx = data.template_vars or {}
            # Inject tenant settings (company_name, logo_url, etc.) into template vars
            from app.services.tenant_settings_service import get_or_create_settings
            tenant_settings = await get_or_create_settings(db, tenant_id=tenant_id, user_id=tenant_id)
            if tenant_settings:
                vars_ctx['company_name'] = getattr(tenant_settings, 'company_name', None) or vars_ctx.get('company_name')
                branding = getattr(tenant_settings, 'branding', None)
                if branding:
                    vars_ctx['logo_url'] = branding.get('logo_url') if isinstance(branding, dict) else getattr(branding, 'logo_url', None)
                vars_ctx['year'] = datetime.now().year
            jinja_template = Template(template.body_html)
            body_html = jinja_template.render(**vars_ctx)
            # Also render subject from template (override the empty subject)
            if not data.subject:
                try:
                    data.subject = Template(template.subject).render(**vars_ctx)
                except Exception:
                    data.subject = template.subject

    # Generate RFC 5322 Message-ID
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    domain = from_email.split("@")[1] if "@" in from_email else "crm.local"
    message_id = f"<{timestamp}.{uuid.uuid4().hex[:8]}@{domain}>"

    # Persist email message record
    message = await message_repo.create(
        db,
        obj_in={
            "related_to_type": data.related_to_type,
            "related_to_id": data.related_to_id,
            "subject": data.subject,
            "to_email": data.to_email,
            "from_email": from_email,
            "body_html": body_html,
            "message_id": message_id,
            "status": "sent",
        },
        tenant_id=tenant_id,
        created_by=email_account.created_by if email_account else tenant_id,
    )

    # Prepare attachments list to pass to the background worker.
    attachments_to_send: list[dict] = []

    # If requested, generate a PDF for a related Quotation and attach it
    if data.include_generated_pdf and data.related_to_type == 'Quotation' and data.related_to_id:
        try:
            presigned_url = await quotation_service.generate_pdf(
                db, quotation_id=data.related_to_id, tenant_id=tenant_id, requested_by=tenant_id
            )
            # Try to get the real quotation number for a better filename
            from app.models.quotation import Quotation
            from sqlalchemy import select as sa_select
            q_result = await db.execute(sa_select(Quotation).where(Quotation.id == data.related_to_id))
            q_obj = q_result.scalar_one_or_none()
            filename = f"{q_obj.quotation_number}.pdf" if q_obj and q_obj.quotation_number else f"quotation-{data.related_to_id}.pdf"
            attachments_to_send.append({"url": presigned_url, "filename": filename})
        except Exception:
            logger.exception("Failed to generate quotation PDF for email attachment")

    # If requested, generate a PDF for a related Invoice and attach it
    if data.include_generated_pdf and data.related_to_type == 'Invoice' and data.related_to_id:
        try:
            from app.services import invoice_service
            presigned_url = await invoice_service.generate_pdf(
                db, invoice_id=data.related_to_id, tenant_id=tenant_id, requested_by=tenant_id
            )
            from app.models.invoice import Invoice
            from sqlalchemy import select as sa_select
            inv_result = await db.execute(sa_select(Invoice).where(Invoice.id == data.related_to_id))
            inv_obj = inv_result.scalar_one_or_none()
            filename = f"{inv_obj.invoice_number}.pdf" if inv_obj and inv_obj.invoice_number else f"invoice-{data.related_to_id}.pdf"
            attachments_to_send.append({"url": presigned_url, "filename": filename})
        except Exception:
            logger.exception("Failed to generate invoice PDF for email attachment")

    # Include any explicit attachment IDs (frontend may provide existing attachment IDs)
    if data.attachment_ids:
        # For now, we will instruct the background worker to fetch attachments by ID via an attachments endpoint.
        for aid in data.attachment_ids:
            attachments_to_send.append({"attachment_id": str(aid)})

    # Dispatch email as a background asyncio task (bypasses broker).
    # This runs directly in the API process event loop which is more reliable.
    import asyncio
    from app.tasks.emails import send_email_direct
    asyncio.create_task(send_email_direct(
        to_email=data.to_email,
        subject=data.subject,
        body=body_html or "No content",
        tenant_id=str(tenant_id),
        attachments=attachments_to_send or None,
    ))

    logger.info(f"Email queued: {data.to_email} | subject='{data.subject}' | tenant={tenant_id} attachments={len(attachments_to_send)}")
    return message


# ── OAuth2 Integration ───────────────────────────────────────────────────────────

async def generate_google_oauth_url(
    db: AsyncSession,
    tenant_id: uuid.UUID,
    user_id: uuid.UUID,
) -> str:
    """Generate Google OAuth2 authorization URL."""
    # Google OAuth2 configuration
    client_id = settings.GOOGLE_OAUTH_CLIENT_ID
    redirect_uri = f"{settings.API_V1_STR}/emails/oauth/callback"
    scope = "https://www.googleapis.com/auth/gmail.send"
    
    params = {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "scope": scope,
        "response_type": "code",
        "access_type": "offline",
        "prompt": "consent",
        "state": secrets.token_urlsafe(32),  # CSRF protection
    }
    
    return f"https://accounts.google.com/o/oauth2/v2/auth?{urlencode(params)}"


async def generate_microsoft_oauth_url(
    db: AsyncSession,
    tenant_id: uuid.UUID,
    user_id: uuid.UUID,
) -> str:
    """Generate Microsoft OAuth2 authorization URL."""
    # Microsoft OAuth2 configuration
    client_id = settings.MICROSOFT_OAUTH_CLIENT_ID
    redirect_uri = f"{settings.API_V1_STR}/emails/oauth/callback"
    scope = "https://graph.microsoft.com/Mail.Send"
    
    params = {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "scope": scope,
        "response_type": "code",
        "response_mode": "query",
        "state": secrets.token_urlsafe(32),  # CSRF protection
    }
    
    return f"https://login.microsoftonline.com/common/oauth2/v2.0/authorize?{urlencode(params)}"


async def handle_oauth_callback(
    db: AsyncSession,
    tenant_id: uuid.UUID,
    user_id: uuid.UUID,
    provider: str,
    code: str,
) -> EmailAccount:
    """
    Exchange OAuth2 authorization code for access/refresh tokens.
    Store the connected email account.
    """
    import httpx
    
    if provider == "google":
        # Exchange code for tokens with Google
        token_url = "https://oauth2.googleapis.com/token"
        data = {
            "code": code,
            "client_id": settings.GOOGLE_OAUTH_CLIENT_ID,
            "client_secret": settings.GOOGLE_OAUTH_CLIENT_SECRET,
            "redirect_uri": f"{settings.API_V1_STR}/emails/oauth/callback",
            "grant_type": "authorization_code",
        }
        
        async with httpx.AsyncClient() as client:
            response = await client.post(token_url, data=data)
            response.raise_for_status()
            tokens = response.json()
        
        # Get user email from Google API
        async with httpx.AsyncClient() as client:
            headers = {"Authorization": f"Bearer {tokens['access_token']}"}
            profile_response = await client.get("https://www.googleapis.com/oauth2/v2/userinfo", headers=headers)
            profile_response.raise_for_status()
            profile = profile_response.json()
            email_address = profile["email"]
        
        access_token = tokens["access_token"]
        refresh_token = tokens.get("refresh_token")
        
    elif provider == "microsoft":
        # Exchange code for tokens with Microsoft
        token_url = "https://login.microsoftonline.com/common/oauth2/v2.0/token"
        data = {
            "code": code,
            "client_id": settings.MICROSOFT_OAUTH_CLIENT_ID,
            "client_secret": settings.MICROSOFT_OAUTH_CLIENT_SECRET,
            "redirect_uri": f"{settings.API_V1_STR}/emails/oauth/callback",
            "grant_type": "authorization_code",
        }
        
        async with httpx.AsyncClient() as client:
            response = await client.post(token_url, data=data)
            response.raise_for_status()
            tokens = response.json()
        
        # Get user email from Microsoft Graph API
        async with httpx.AsyncClient() as client:
            headers = {"Authorization": f"Bearer {tokens['access_token']}"}
            profile_response = await client.get("https://graph.microsoft.com/v1.0/me", headers=headers)
            profile_response.raise_for_status()
            profile = profile_response.json()
            email_address = profile["mail"] or profile["userPrincipalName"]
        
        access_token = tokens["access_token"]
        refresh_token = tokens.get("refresh_token")
    else:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported OAuth provider: {provider}"
        )
    
    # Check if account already exists
    existing = await db.execute(
        select(EmailAccount).where(
            EmailAccount.tenant_id == tenant_id,
            EmailAccount.user_id == user_id,
            EmailAccount.provider == provider,
            EmailAccount.email_address == email_address,
            EmailAccount.is_deleted == False
        )
    )
    existing_account = existing.scalar_one_or_none()
    
    if existing_account:
        # Update tokens
        await account_repo.update(
            db,
            id=existing_account.id,
            tenant_id=tenant_id,
            obj_in={
                "access_token": access_token,
                "refresh_token": refresh_token,
                "is_active": True,
            },
            updated_by=user_id,
            skip_version_check=True,
        )
        return existing_account
    else:
        # Create new account
        return await account_repo.create(
            db,
            obj_in={
                "user_id": user_id,
                "provider": provider,
                "email_address": email_address,
                "access_token": access_token,
                "refresh_token": refresh_token,
                "is_active": True,
                "is_primary": False,
            },
            tenant_id=tenant_id,
            created_by=user_id,
        )


async def list_email_accounts(
    db: AsyncSession,
    tenant_id: uuid.UUID,
    user_id: uuid.UUID,
) -> list[EmailAccount]:
    """List connected email accounts for a user."""
    items, _ = await account_repo.list(
        db,
        tenant_id=tenant_id,
        filters={"user_id": user_id},
    )
    return items


async def disconnect_email_account(
    db: AsyncSession,
    tenant_id: uuid.UUID,
    user_id: uuid.UUID,
    account_id: uuid.UUID,
) -> bool:
    """Disconnect and soft-delete an email account."""
    return await account_repo.soft_delete(
        db, id=account_id, tenant_id=tenant_id, deleted_by=user_id
    )


# ── Email Tracking ───────────────────────────────────────────────────────────────

async def record_email_open(
    db: AsyncSession,
    tracking_id: str,
) -> None:
    """Record an email open event from tracking pixel."""
    # Decode tracking_id to get email_message_id
    try:
        message_id = uuid.UUID(tracking_id)
    except ValueError:
        logger.warning(f"Invalid tracking ID: {tracking_id}")
        return
    
    # Get the message
    result = await db.execute(
        select(EmailMessage).where(
            EmailMessage.id == message_id,
            EmailMessage.is_deleted == False
        )
    )
    message = result.scalar_one_or_none()
    
    if not message:
        logger.warning(f"Email message not found for tracking: {tracking_id}")
        return
    
    # Update message status
    message.status = "opened"
    
    # Record tracking event
    await tracking_repo.create(
        db,
        obj_in={
            "email_message_id": message_id,
            "event_type": "open",
            "ip_address": None,  # Could be extracted from request
            "user_agent": None,
        },
        tenant_id=message.tenant_id,
        created_by=None,  # System event
    )
    
    await db.commit()
    logger.info(f"Email open recorded for message {message_id}")


async def record_email_click(
    db: AsyncSession,
    tracking_id: str,
    url: str,
) -> None:
    """Record an email click event."""
    # Decode tracking_id to get email_message_id
    try:
        message_id = uuid.UUID(tracking_id)
    except ValueError:
        logger.warning(f"Invalid tracking ID: {tracking_id}")
        return
    
    # Get the message
    result = await db.execute(
        select(EmailMessage).where(
            EmailMessage.id == message_id,
            EmailMessage.is_deleted == False
        )
    )
    message = result.scalar_one_or_none()
    
    if not message:
        logger.warning(f"Email message not found for tracking: {tracking_id}")
        return
    
    # Update message status
    message.status = "clicked"
    
    # Record tracking event
    await tracking_repo.create(
        db,
        obj_in={
            "email_message_id": message_id,
            "event_type": "click",
            "ip_address": None,
            "user_agent": None,
        },
        tenant_id=message.tenant_id,
        created_by=None,  # System event
    )
    
    await db.commit()
    logger.info(f"Email click recorded for message {message_id} to {url}")
