"""
Automation dispatcher task.
Reads a rule from DB, evaluates conditions, and dispatches the appropriate action.
"""
import uuid
import logging
import time

from app.tasks.broker import broker
from app.db.session import AsyncSessionLocal

logger = logging.getLogger(__name__)


@broker.task(retry_on_error=True, max_retries=3)
async def execute_automation_task(
    rule_id: str,
    trigger_payload: dict,
    tenant_id: str,
) -> None:
    """TaskIQ broker wrapper — delegates to the direct implementation."""
    await execute_automation_task_direct(rule_id, trigger_payload, tenant_id)


async def execute_automation_task_direct(
    rule_id: str,
    trigger_payload: dict,
    tenant_id: str,
) -> None:
    """
    Dispatcher that evaluates a single automation rule and fires its actions.
    Called directly via asyncio.create_task from the API process.
    """
    from sqlalchemy import select
    from app.models.automation import AutomationRule
    from app.services.automation_history_service import create_history, update_history

    start_time = time.time()
    logger.info(f"[AUTOMATION] Executing rule={rule_id} trigger_payload={trigger_payload} tenant={tenant_id}")

    async with AsyncSessionLocal() as db:
        result = await db.execute(
            select(AutomationRule).where(
                AutomationRule.id == uuid.UUID(rule_id),
                AutomationRule.tenant_id == uuid.UUID(tenant_id),
                AutomationRule.is_active == True,
                AutomationRule.is_deleted == False,
            )
        )
        rule = result.scalar_one_or_none()

        if not rule:
            logger.warning(f"[AUTOMATION] Rule {rule_id} not found or inactive — skipping.")
            return

        # Create history record
        history = await create_history(
            db,
            rule_id=rule.id,
            tenant_id=uuid.UUID(tenant_id),
            trigger_event=rule.trigger_event,
            trigger_payload=trigger_payload,
        )

        # Update to running status
        await update_history(
            db,
            history_id=history.id,
            tenant_id=uuid.UUID(tenant_id),
            status="running",
        )

        logs = []
        success = True

        try:
            # Evaluate conditions: all condition keys must match the payload
            conditions = rule.conditions or {}
            if conditions:
                for key, expected_value in conditions.items():
                    actual_value = trigger_payload.get(key)
                    if actual_value != expected_value:
                        logs.append({
                            "message": f"Condition not met: {key}={actual_value!r} != {expected_value!r}",
                            "type": "condition_check"
                        })
                        success = False
                        logger.info(
                            f"[AUTOMATION] Rule {rule_id} condition not met: "
                            f"{key}={actual_value!r} != {expected_value!r} — skipping."
                        )
                        break

            if success:
                # Dispatch each action
                actions = rule.actions or []
                for action in actions:
                    action_type = action.get("type")

                    if action_type == "send_email":
                        await _dispatch_email(action, trigger_payload, tenant_id)
                        logs.append({"message": f"Executed send_email action", "type": "action"})

                    elif action_type in ("notify_user", "notify_manager"):
                        await _dispatch_notify_manager(action, trigger_payload, tenant_id, db)
                        logs.append({"message": f"Executed notify_user action", "type": "action"})

                    else:
                        logs.append({"message": f"Unknown action type: {action_type}", "type": "warning"})
                        logger.warning(f"[AUTOMATION] Unknown action type: {action_type}")

        except Exception as e:
            success = False
            logs.append({"message": f"Error during execution: {str(e)}", "type": "error"})
            logger.error(f"[AUTOMATION] Error executing rule {rule_id}: {e}", exc_info=True)

        # Update history with final status
        execution_time_ms = int((time.time() - start_time) * 1000)
        await update_history(
            db,
            history_id=history.id,
            tenant_id=uuid.UUID(tenant_id),
            status="success" if success else "failed",
            logs=logs,
            execution_time_ms=execution_time_ms,
        )

        logger.info(f"[AUTOMATION] Rule {rule_id} completed with status: {'success' if success else 'failed'}")


async def _dispatch_email(action: dict, payload: dict, tenant_id: str):
    from app.services.email_service import send_email
    from app.db.session import AsyncSessionLocal

    template_id   = action.get("template_id")
    template_vars = action.get("template_vars", {})

    to_field = action.get("to_field", "email")
    to = (
        payload.get(to_field)
        or payload.get("email")
        or payload.get("customer_email")
        or payload.get("owner_email")
    )

    if not to:
        logger.warning("[AUTOMATION] send_email action missing recipient email — skipping.")
        return

    if template_id:
        async with AsyncSessionLocal() as db:
            try:
                from app.schemas.email import SendEmailRequest
                import uuid as _uuid
                from datetime import date

                entity_type = payload.get("entity_type", "")
                entity_id   = payload.get("entity_id", "")

                # Build template_vars that satisfy ALL template variable names
                built_vars: dict = {
                    # Universal
                    "first_name":       payload.get("first_name", payload.get("customer_name", "Valued Customer")),
                    "last_name":        payload.get("last_name", ""),
                    # company_name will be injected from tenant settings in email_service
                    "sender_name":      payload.get("owner_name", "The Team"),
                    "sender_title":     "",
                    "year":             str(date.today().year),
                    # Lead
                    "lead_name":        f"{payload.get('first_name','')} {payload.get('last_name','')}".strip()
                                        or payload.get("lead_name", ""),
                    "owner_name":       payload.get("owner_name", ""),
                    "lead_link":        f"/leads/{entity_id}" if entity_type == "Lead" else "",
                    # Deal
                    "deal_name":        payload.get("name", payload.get("deal_name", "")),
                    "deal_value":       f"${float(payload.get('amount', 0)):,.2f}",
                    "deal_link":        f"/deals/{entity_id}" if entity_type == "Deal" else "",
                    # Invoice
                    "invoice_number":   payload.get("invoice_number", ""),
                    "amount_due":       f"${float(payload.get('total_amount', 0)):,.2f}",
                    "amount":           f"${float(payload.get('total_amount', 0)):,.2f}",
                    "due_date":         payload.get("due_date", ""),
                    "invoice_link":     f"/invoices/{entity_id}" if entity_type == "Invoice" else "",
                    "customer_name":    payload.get("customer_name", payload.get("first_name", "Valued Customer")),
                    "payment_date":     str(date.today()),
                    "payment_method":   "Online",
                    "receipt_link":     "",
                    "payment_link":     "",
                    # Quotation
                    "quotation_number": payload.get("quotation_number", ""),
                    "total_amount":     f"${float(payload.get('total_amount', 0)):,.2f}",
                    "accept_link":      payload.get("accept_link", ""),
                    "valid_days":       "30",
                    "issue_date":       str(date.today()),
                    "expiry_date":      payload.get("valid_until", ""),
                    "quotation_link":   f"/quotations/{entity_id}" if entity_type == "Quotation" else "",
                    # Ticket
                    "ticket_number":    payload.get("ticket_number", ""),
                    "ticket_subject":   payload.get("subject", payload.get("ticket_subject", "")),
                    "ticket_priority":  payload.get("priority", "Normal"),
                    "response_time":    "24 hours",
                    "resolution_details": "",
                    # Task
                    "task_title":       payload.get("task_title", ""),
                    "task_priority":    payload.get("priority", "Normal"),
                    "assignee_name":    payload.get("owner_name", ""),
                    "task_link":        "",
                    # Generic fallbacks
                    "meeting_link":     "",
                    "calendar_link":    "",
                    "portal_link":      "",
                    "support_email":    "",
                    "phone_number":     "",
                    "proposal_link":    "",
                    "meeting_summary":  "",
                    "next_step_1":      "",
                    "next_step_2":      "",
                    "update_1":         "",
                    "update_2":         "",
                    "update_3":         "",
                }

                # Override with any user-provided template_vars (resolve {{field}} refs)
                for k, v in template_vars.items():
                    if isinstance(v, str) and v.startswith("{{") and v.endswith("}}"):
                        built_vars[k] = payload.get(v.strip("{}").strip(), v)
                    else:
                        built_vars[k] = v

                include_pdf = entity_type in ("Invoice", "Quotation") and bool(entity_id)

                req = SendEmailRequest(
                    to_email=to,
                    subject="",
                    body_html="",
                    template_id=_uuid.UUID(template_id),
                    template_vars=built_vars,
                    related_to_type=entity_type or None,
                    related_to_id=_uuid.UUID(entity_id) if entity_id else None,
                    include_generated_pdf=include_pdf,
                )
                await send_email(db, tenant_id=_uuid.UUID(tenant_id), data=req)
                logger.info(f"[AUTOMATION] Email sent via template {template_id} to {to} (pdf={include_pdf})")
            except Exception as e:
                logger.error(f"[AUTOMATION] Failed to send email with template: {e}", exc_info=True)
                import asyncio
                from app.tasks.emails import send_email_direct
                asyncio.create_task(send_email_direct(
                    to_email=to, subject="Automation Notification",
                    body="<p>Automated notification from CRM.</p>", tenant_id=tenant_id
                ))
    else:
        import asyncio
        from app.tasks.emails import send_email_direct
        subject = action.get("subject", "Notification from CRM")
        body    = action.get("body", "<p>Automated notification.</p>")
        asyncio.create_task(send_email_direct(to_email=to, subject=subject, body=body, tenant_id=tenant_id))
        logger.info(f"[AUTOMATION] Queued send_email to {to} (direct mode)")


async def _dispatch_create_task(action: dict, payload: dict, tenant_id: str, db):
    from app.models.task import Task
    from app.db.repository import GenericRepository
    from datetime import datetime, timezone, timedelta

    related_to_type = payload.get("entity_type", "Lead")
    related_to_id_str = payload.get("entity_id")
    if not related_to_id_str:
        logger.warning("[AUTOMATION] create_task action missing entity_id — skipping.")
        return

    task_repo = GenericRepository(Task)
    user_id = payload.get("user_id")
    created_by_system = False
    
    if not user_id:
        logger.warning("[AUTOMATION] create_task action missing user_id — marking as system-created")
        user_id = None  # Will be set to NULL in database
        created_by_system = True
    
    task = await task_repo.create(
        db,
        obj_in={
            "title": action.get("title", "Automated Follow-up Task"),
            "description": action.get("description", "Created automatically by automation rule."),
            "priority": action.get("priority", "Medium"),
            "status": "Pending",
            "related_to_type": related_to_type,
            "related_to_id": uuid.UUID(related_to_id_str),
            "due_date": datetime.now(timezone.utc) + timedelta(days=action.get("due_in_days", 1)),
            "created_by_system": created_by_system,
        },
        tenant_id=uuid.UUID(tenant_id),
        created_by=user_id,
    )
    logger.info(f"[AUTOMATION] Task created for {related_to_type}:{related_to_id_str}")


async def _dispatch_notify_manager(action: dict, payload: dict, tenant_id: str, db):
    """
    Create a real in-app Notification record for the tenant's assigned manager.
    The user_id to notify is resolved from the action config or the payload.
    """
    from app.models.notification import Notification
    from app.db.repository import GenericRepository

    manager_id_str = action.get("manager_id") or payload.get("owner_id")
    if not manager_id_str:
        logger.warning("[AUTOMATION] notify_manager: no manager_id in action or payload — skipping.")
        return

    message = action.get("message", f"Automation triggered: {payload.get('entity_type', 'entity')} updated.")
    action_url = action.get("action_url")

    notif_repo = GenericRepository(Notification)
    user_id = payload.get("user_id")
    created_by_system = False
    
    if not user_id:
        logger.warning("[AUTOMATION] notify_manager action missing user_id — marking as system-created")
        user_id = None  # Will be set to NULL in database
        created_by_system = True

    notif = await notif_repo.create(
        db,
        obj_in={
            "user_id": uuid.UUID(manager_id_str),
            "type": "automation_trigger",
            "message": message,
            "action_url": action_url,
            "is_read": False,
            "created_by_system": created_by_system,
        },
        tenant_id=uuid.UUID(tenant_id),
        created_by=user_id,
    )
    
    # Broadcast via WebSocket
    from app.services.websocket_manager import manager
    import asyncio
    asyncio.create_task(manager.send_personal_message(
        {"type": "new_notification", "message": message, "action_url": action_url},
        tenant_id=tenant_id,
        user_id=manager_id_str
    ))
    
    logger.info(f"[AUTOMATION] Notification created for manager {manager_id_str}: {message}")

