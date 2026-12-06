from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession
import uuid

from app.db.session import get_db
from app.api.dependencies.auth import get_current_user_id, get_current_tenant_id, RoleChecker
from app.schemas.email import EmailTemplateCreate, EmailTemplateUpdate, EmailTemplateResponse, SendEmailRequest
from app.services import email_service
from app.core.responses import ok, paginated, ApiResponse
from app.core.config import settings

router = APIRouter(prefix="/emails", tags=["Email Integration"])

_read  = Depends(RoleChecker(["emails:read"]))
_write = Depends(RoleChecker(["emails:write"]))


@router.post("/templates", response_model=ApiResponse[EmailTemplateResponse], status_code=status.HTTP_201_CREATED)
async def create_template(
    payload: EmailTemplateCreate,
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    user_id: uuid.UUID = Depends(get_current_user_id),
    _: None = _write,
):
    """Create a new email template."""
    template = await email_service.create_template(db, tenant_id, payload, created_by=user_id)
    return ok(EmailTemplateResponse.model_validate(template).model_dump(), "Template created")


@router.get("/templates")
async def list_templates(
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    _: None = _read,
):
    """List all email templates."""
    templates, total = await email_service.list_templates(db, tenant_id, skip=skip, limit=limit)
    return paginated(
        [EmailTemplateResponse.model_validate(t).model_dump() for t in templates],
        total=total, skip=skip, limit=limit,
    )


@router.get("/templates/{template_id}", response_model=ApiResponse[EmailTemplateResponse])
async def get_template(
    template_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    _: None = _read,
):
    """Get an email template by ID."""
    template = await email_service.get_template(db, tenant_id, template_id)
    return ok(EmailTemplateResponse.model_validate(template).model_dump())


@router.put("/templates/{template_id}", response_model=ApiResponse[EmailTemplateResponse])
async def update_template(
    template_id: uuid.UUID,
    payload: EmailTemplateUpdate,
    expected_version: int = Query(..., description="Optimistic lock version"),
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    user_id: uuid.UUID = Depends(get_current_user_id),
    _: None = _write,
):
    """Update an email template."""
    template = await email_service.update_template(
        db, tenant_id, template_id, payload,
        updated_by=user_id, expected_version=expected_version,
    )
    return ok(EmailTemplateResponse.model_validate(template).model_dump())


@router.delete("/templates/{template_id}", status_code=status.HTTP_200_OK)
async def delete_template(
    template_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    user_id: uuid.UUID = Depends(get_current_user_id),
    _: None = _write,
):
    """Soft-delete an email template."""
    await email_service.delete_template(db, tenant_id, template_id, deleted_by=user_id)
    return ok({"message": "Template deleted"})


@router.post("/send", response_model=ApiResponse[dict])
async def send_email(
    payload: SendEmailRequest,
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    _: None = _write,
):
    """Send an email and track it."""
    message = await email_service.send_email(db, tenant_id, payload)
    return ok({"message_id": str(message.id)}, "Email queued for sending")


@router.get("/oauth/google/connect")
async def google_oauth_connect(
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    user_id: uuid.UUID = Depends(get_current_user_id),
    _: None = _write,
):
    """
    Generate Google OAuth2 authorization URL for email account connection.
    Redirects user to Google consent screen.
    """
    from app.services.email_service import generate_google_oauth_url
    auth_url = await generate_google_oauth_url(db, tenant_id, user_id)
    return ok({"auth_url": auth_url}, "Google OAuth authorization URL generated")


@router.get("/oauth/microsoft/connect")
async def microsoft_oauth_connect(
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    user_id: uuid.UUID = Depends(get_current_user_id),
    _: None = _write,
):
    """
    Generate Microsoft OAuth2 authorization URL for email account connection.
    Redirects user to Microsoft consent screen.
    """
    from app.services.email_service import generate_microsoft_oauth_url
    auth_url = await generate_microsoft_oauth_url(db, tenant_id, user_id)
    return ok({"auth_url": auth_url}, "Microsoft OAuth authorization URL generated")


@router.post("/oauth/callback")
async def oauth_callback(
    code: str,
    provider: str,
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    user_id: uuid.UUID = Depends(get_current_user_id),
    _: None = _write,
):
    """
    OAuth2 callback endpoint to exchange authorization code for access/refresh tokens.
    Stores the connected email account.
    """
    from app.services.email_service import handle_oauth_callback
    email_account = await handle_oauth_callback(
        db, tenant_id, user_id, provider, code
    )
    return ok({"email": email_account.email_address}, f"{provider.capitalize()} email account connected successfully")


@router.get("/accounts")
async def list_email_accounts(
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    user_id: uuid.UUID = Depends(get_current_user_id),
    _: None = _read,
):
    """List connected email accounts for the current user."""
    accounts = await email_service.list_email_accounts(db, tenant_id, user_id)
    return ok([{
        "id": str(acc.id),
        "provider": acc.provider,
        "email_address": acc.email_address,
        "is_active": acc.is_active,
        "is_primary": acc.is_primary,
    } for acc in accounts])


@router.delete("/accounts/{account_id}")
async def disconnect_email_account(
    account_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    user_id: uuid.UUID = Depends(get_current_user_id),
    _: None = _write,
):
    """Disconnect and delete an email account."""
    await email_service.disconnect_email_account(db, tenant_id, user_id, account_id)
    return ok({"message": "Email account disconnected"})


@router.get("/tracking/{tracking_id}")
async def track_email_open(
    tracking_id: str,
    db: AsyncSession = Depends(get_db),
):
    """
    Email tracking pixel endpoint for open tracking.
    Returns a 1x1 transparent GIF and records the open event.
    """
    from fastapi import Response
    from app.services.email_service import record_email_open
    await record_email_open(db, tracking_id)
    
    # Return 1x1 transparent GIF
    gif_data = b'\x47\x49\x46\x38\x39\x61\x01\x00\x01\x00\x00\x00\x00\x21\xf9\x04\x01\x00\x00\x00\x00\x2c\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02\x4c\x01\x00\x3b'
    return Response(content=gif_data, media_type="image/gif")


@router.get("/tracking/click/{tracking_id}")
async def track_email_click(
    tracking_id: str,
    url: str,
    db: AsyncSession = Depends(get_db),
):
    """
    Email click tracking endpoint.
    Records the click event and redirects to the original URL.
    """
    from fastapi import RedirectResponse
    from app.services.email_service import record_email_click
    await record_email_click(db, tracking_id, url)
    return RedirectResponse(url=url)


# ── Thread View ───────────────────────────────────────────────────────────────

@router.get("/threads/{contact_id}", response_model=ApiResponse[list])
async def get_email_threads(
    contact_id: uuid.UUID,
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    _: None = _read,
):
    """
    Thread view: all emails sent to/from a contact, grouped by thread_id.

    Returns a list of thread groups, each containing:
      - thread_id (str | null)
      - subject (str) — from the first message in the thread
      - message_count (int)
      - last_sent_at (datetime)
      - messages (list) — ordered oldest-first within the thread

    EmailMessages are looked up by related_to_type='Contact' and related_to_id=contact_id.
    If the Contact has an email address on record, messages sent to that email are
    also included (cross-referenced by to_email / from_email).
    """
    from sqlalchemy import select, or_
    from app.models.email import EmailMessage
    from app.models.contact import Contact

    # Look up the contact to get their email address for cross-referencing
    contact_result = await db.execute(
        select(Contact).where(
            Contact.id == contact_id,
            Contact.tenant_id == tenant_id,
            Contact.is_deleted == False,
        )
    )
    contact = contact_result.scalar_one_or_none()
    if not contact:
        from fastapi import HTTPException
        raise HTTPException(status_code=404, detail="Contact not found.")

    # Fetch all messages related to this contact — either via the polymorphic
    # related_to_id link OR by matching the contact's email address
    conditions = [
        EmailMessage.tenant_id == tenant_id,
        EmailMessage.is_deleted == False,
    ]
    if contact.email:
        conditions_or = or_(
            (EmailMessage.related_to_type == "Contact") & (EmailMessage.related_to_id == contact_id),
            EmailMessage.to_email == contact.email,
            EmailMessage.from_email == contact.email,
        )
    else:
        conditions_or = (
            (EmailMessage.related_to_type == "Contact") & (EmailMessage.related_to_id == contact_id)
        )

    result = await db.execute(
        select(EmailMessage)
        .where(*conditions, conditions_or)
        .order_by(EmailMessage.created_at.asc())
        .offset(skip)
        .limit(limit)
    )
    messages = result.scalars().all()

    # Group messages by thread_id (messages without a thread_id each form their own group)
    threads: dict[str, dict] = {}
    for msg in messages:
        key = msg.thread_id or str(msg.id)   # lone messages use their own id as the key
        if key not in threads:
            threads[key] = {
                "thread_id": msg.thread_id,
                "subject": msg.subject,
                "message_count": 0,
                "last_sent_at": None,
                "messages": [],
            }
        threads[key]["message_count"] += 1
        threads[key]["last_sent_at"] = msg.created_at.isoformat() if msg.created_at else None
        threads[key]["messages"].append({
            "id": str(msg.id),
            "subject": msg.subject,
            "to_email": msg.to_email,
            "from_email": msg.from_email,
            "status": msg.status,
            "message_id": msg.message_id,
            "sent_at": msg.created_at.isoformat() if msg.created_at else None,
        })

    # Return newest-thread-first
    thread_list = sorted(
        threads.values(),
        key=lambda t: t["last_sent_at"] or "",
        reverse=True,
    )
    return ok(thread_list)
