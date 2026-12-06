"""
Email background tasks using TaskIQ.
Sends emails via SMTP with auto-retry and DLQ support.

Retry flow:
  send_email_task  →  fails  →  TaskIQ retries up to MAX_RETRIES
                               → after final failure, on_error middleware
                                 calls _write_to_dlq() to persist the failure.
"""
import logging
import uuid
import aiosmtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

from app.tasks.broker import broker
from app.core.config import settings

logger = logging.getLogger(__name__)

MAX_RETRIES = 3


async def _write_to_dlq(
    to_email: str,
    subject: str,
    body: str,
    tenant_id: str,
    error: str,
    retry_count: int,
) -> None:
    """
    Persist a permanently-failed email job to the dead_letter_jobs table.
    Called both from the on_error hook AND from the explicit DLQ handler task
    so the DLQ is always written regardless of how the failure is surfaced.
    """
    from app.db.session import AsyncSessionLocal
    from app.models.dlq import DeadLetterJob

    logger.error(f"[DLQ] Email to={to_email} permanently failed after {retry_count} retries: {error}")

    async with AsyncSessionLocal() as db:
        try:
            dlq_entry = DeadLetterJob(
                tenant_id=uuid.UUID(tenant_id),
                # created_by is nullable — use None for system-generated DLQ entries
                created_by=None,
                job_name="send_email_task",
                payload={
                    "to_email": to_email,
                    "subject": subject,
                    "tenant_id": tenant_id,
                },
                error_message=str(error)[:2000],   # cap to prevent DB overflow
                retry_count=retry_count,
            )
            db.add(dlq_entry)
            await db.commit()
            logger.info(f"[DLQ] Wrote failure record for email to={to_email}")
        except Exception as db_exc:
            logger.critical(f"[DLQ] Failed to write to DLQ table: {db_exc}")


@broker.task(retry_on_error=True, max_retries=MAX_RETRIES)
async def send_email_task(
    to_email: str,
    subject: str,
    body: str,
    tenant_id: str,
    attachments: list[dict] | None = None,
    retry_count: int = 0,
) -> None:
    """TaskIQ broker task wrapper — delegates to the direct implementation."""
    await send_email_direct(
        to_email=to_email,
        subject=subject,
        body=body,
        tenant_id=tenant_id,
        attachments=attachments,
        retry_count=retry_count,
    )


async def send_email_direct(
    to_email: str,
    subject: str,
    body: str,
    tenant_id: str,
    attachments: list[dict] | None = None,
    retry_count: int = 0,
) -> None:
    """
    Sends an email via SMTP.
    On failure, TaskIQ retries up to MAX_RETRIES times automatically
    (retry_on_error=True). After all retries are exhausted TaskIQ raises
    the final exception — the on_error middleware below intercepts it and
    writes the job to the DLQ.
    """
    logger.info(f"[EMAIL] Sending to={to_email} subject='{subject}' tenant={tenant_id}")

    if not settings.SMTP_USER or not settings.SMTP_PASSWORD:
        logger.warning("[EMAIL] SMTP credentials not configured — skipping email send.")
        return

    try:
        msg = MIMEMultipart("alternative")
        msg["Subject"] = subject
        msg["From"] = settings.SMTP_FROM_EMAIL
        msg["To"] = to_email
        msg.attach(MIMEText(body, "html"))

        # Attach files provided as presigned URLs by downloading their bytes
        if isinstance(attachments, list) and attachments:
            import httpx
            from email.mime.base import MIMEBase
            from email import encoders
            for att in attachments:
                try:
                    if att.get('url'):
                        async with httpx.AsyncClient(timeout=30.0) as client:
                            r = await client.get(att['url'])
                            r.raise_for_status()
                            content = r.content
                        part = MIMEBase('application', 'pdf')
                        part.set_payload(content)
                        encoders.encode_base64(part)
                        part.add_header('Content-Disposition', f'attachment; filename="{att.get("filename","attachment.pdf")}"')
                        msg.attach(part)
                    elif att.get('attachment_id'):
                        # Background worker cannot download protected attachments without auth.
                        # Skip attachment_id handling for now.
                        logger.info(f"Skipping attachment_id={att.get('attachment_id')} in background worker")
                        continue
                except Exception:
                    logger.exception("Failed to fetch attachment for email send")

        await aiosmtplib.send(
            msg,
            hostname=settings.SMTP_HOST,
            port=settings.SMTP_PORT,
            start_tls=settings.SMTP_TLS,
            username=settings.SMTP_USER,
            password=settings.SMTP_PASSWORD,
        )
        logger.info(f"[EMAIL] Successfully sent to {to_email}")

    except Exception as exc:
        logger.error(f"[EMAIL] Failed (retry {retry_count}/{MAX_RETRIES}): {exc}")
        raise  # Re-raise so TaskIQ increments the retry counter


# ── TaskIQ on_error middleware — fires when all retries are exhausted ─────────
#
# TaskIQ does not have a built-in "on final failure" callback on @broker.task,
# but we can use the broker's on_error signal / middleware pattern.
# The cleanest portable approach is a separate "error task" that the caller
# chains in, OR we wrap the task execution in a try/except at the call site.
#
# Since TaskIQ's ListQueueBroker doesn't support middleware registration in the
# same way as Celery, the practical pattern is:
#
#   1. send_email_task raises on each failure → TaskIQ retries
#   2. On the FINAL retry failure, the exception propagates to the worker loop.
#   3. We register a post-execute hook via broker.add_middlewares so the DLQ
#      handler runs synchronously inside the worker after the final failure.
#
# Implementation: wrap the worker startup in main.py to register the middleware.
# Here we expose the DLQ writer as a standalone task so it can also be called
# explicitly if needed (e.g. from tests or monitoring scripts).

@broker.task(task_name="send_email_task_dlq_handler")
async def send_email_task_dlq_handler(
    to_email: str,
    subject: str,
    body: str,
    tenant_id: str,
    error: str,
    retry_count: int = MAX_RETRIES,
) -> None:
    """
    Explicit DLQ handler task.
    Can be called directly when email delivery fails permanently.
    Also invoked by the TaskIQ error middleware registered in broker_middleware.py.
    """
    await _write_to_dlq(
        to_email=to_email,
        subject=subject,
        body=body,
        tenant_id=tenant_id,
        error=error,
        retry_count=retry_count,
    )
