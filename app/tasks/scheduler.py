import logging
from app.tasks.broker import broker
from app.db.session import AsyncSessionLocal
from sqlalchemy import select
from datetime import datetime, timedelta, timezone
import uuid
from app.services.automation_service import evaluate_trigger

logger = logging.getLogger(__name__)

@broker.task(schedule=[{"cron": "0 1 * * *"}]) # Run at 1 AM every day
async def check_expired_quotations():
    """Daily cron job to mark expired quotations."""
    from sqlalchemy import update as sql_update
    from app.models.quotation import Quotation
    
    logger.info("[SCHEDULER] Checking for expired quotations...")
    
    async with AsyncSessionLocal() as db:
        today = datetime.now(timezone.utc).date()
        now = datetime.now(timezone.utc)
        
        # Update quotations where valid_until < today and status is not already Expired/Rejected/Accepted
        stmt = (
            sql_update(Quotation)
            .where(
                Quotation.status.notin_(["Expired", "Rejected", "Accepted"]),
                Quotation.valid_until < today,
                Quotation.is_deleted == False,
            )
            .values(status="Expired", updated_at=now)
            .returning(Quotation.id, Quotation.tenant_id, Quotation.quote_number, Quotation.customer_id, Quotation.created_by)
        )
        result = await db.execute(stmt)
        updated_rows = result.fetchall()
        await db.commit()
        
        if not updated_rows:
            logger.info("[SCHEDULER] No quotations to mark as expired.")
            return
        
        logger.info(f"[SCHEDULER] Marked {len(updated_rows)} quotation(s) as Expired.")
        
        # Fire automation triggers for expired quotations
        for row in updated_rows:
            try:
                await evaluate_trigger(
                    db,
                    tenant_id=row.tenant_id,
                    trigger_event="quotation_expired",
                    payload={
                        "entity_type": "Quotation",
                        "entity_id": str(row.id),
                        "quotation_number": row.quote_number,
                        "customer_id": str(row.customer_id),
                    },
                )
            except Exception as exc:
                logger.warning(f"[SCHEDULER] Automation trigger failed for quotation {row.id}: {exc}")


@broker.task(schedule=[{"cron": "0 2 * * *"}])  # Run at 2 AM every day
async def check_overdue_invoices(db=None):
    """
    Daily cron: bulk-update overdue invoices, fire automation triggers,
    and send in-app notifications to invoice owners.

    Accepts an optional `db` session for testability — when called from the
    TaskIQ worker `db` is None and a fresh AsyncSessionLocal() is opened.
    Tests can inject their own session to avoid event-loop conflicts.
    """
    from sqlalchemy import update as sql_update
    from app.models.invoice import Invoice
    from app.services.automation_service import evaluate_trigger
    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def _session():
        """Yield the injected session, or open a fresh one if none provided."""
        if db is not None:
            yield db
        else:
            async with AsyncSessionLocal() as session:
                yield session

    logger.info("[SCHEDULER] Checking for overdue invoices...")

    async with _session() as session:
        today = datetime.now(timezone.utc).date()
        now = datetime.now(timezone.utc)

        # ── Step 1: bulk UPDATE status to "Overdue" ──────────────────────────
        stmt = (
            sql_update(Invoice)
            .where(
                Invoice.status.notin_(["Paid", "Overdue"]),
                Invoice.due_date < today,
                Invoice.is_deleted == False,
            )
            .values(status="Overdue", updated_at=now)
            .returning(Invoice.id, Invoice.tenant_id, Invoice.invoice_number, Invoice.customer_id, Invoice.created_by)
        )
        result = await session.execute(stmt)
        updated_rows = result.fetchall()
        await session.commit()

        if not updated_rows:
            logger.info("[SCHEDULER] No invoices to mark as overdue.")
            return

        logger.info(f"[SCHEDULER] Marked {len(updated_rows)} invoice(s) as Overdue.")

        # ── Step 2: fire automation triggers + in-app notifications ──────────
        for row in updated_rows:
            try:
                await evaluate_trigger(
                    session,
                    tenant_id=row.tenant_id,
                    trigger_event="invoice_overdue",
                    payload={
                        "entity_type": "Invoice",
                        "entity_id": str(row.id),
                        "invoice_number": row.invoice_number,
                        "customer_id": str(row.customer_id),
                    },
                )
            except Exception as exc:
                logger.warning(f"[SCHEDULER] Automation trigger failed for invoice {row.id}: {exc}")

            if row.created_by:
                try:
                    from app.models.notification import Notification
                    from app.db.repository import GenericRepository
                    notif_repo = GenericRepository(Notification)
                    await notif_repo.create(
                        session,
                        obj_in={
                            "user_id": row.created_by,
                            "type": "invoice_overdue",
                            "message": f"Invoice {row.invoice_number} is now overdue.",
                            "action_url": f"/invoices/{row.id}",
                            "is_read": False,
                            "created_by_system": True,
                        },
                        tenant_id=row.tenant_id,
                        created_by=row.created_by,
                    )
                except Exception as exc:
                    logger.warning(f"[SCHEDULER] Notification failed for invoice {row.id}: {exc}")


@broker.task(schedule=[{"cron": "0 3 * * *"}]) # Run at 3 AM every day
async def process_recurring_tasks():
    """Daily cron job to create new instances of completed recurring tasks."""
    from app.models.task import Task
    from app.services.task_service import create_task
    from app.schemas.task import TaskCreate
    
    logger.info("[SCHEDULER] Processing recurring tasks...")
    
    async with AsyncSessionLocal() as db:
        # Find completed tasks with recurrence rules
        stmt = select(Task).where(
            Task.status == "Completed",
            Task.recurrence_rule.isnot(None),
            Task.recurrence_rule.in_(["daily", "weekly", "monthly"]),
            Task.is_deleted == False
        )
        result = await db.execute(stmt)
        tasks = result.scalars().all()
        
        created_count = 0
        for task in tasks:
            # Calculate next due date based on recurrence rule
            if task.recurrence_rule == "daily":
                next_due = datetime.now(timezone.utc) + timedelta(days=1)
            elif task.recurrence_rule == "weekly":
                next_due = datetime.now(timezone.utc) + timedelta(weeks=1)
            elif task.recurrence_rule == "monthly":
                next_due = datetime.now(timezone.utc) + timedelta(days=30)
            else:
                continue
            
            # Create new task instance
            task_data = TaskCreate(
                title=task.title,
                description=task.description,
                due_date=next_due,
                priority=task.priority,
                status="Pending",
                assigned_to=task.assigned_to,
                related_to_type=task.related_to_type,
                related_to_id=task.related_to_id,
                recurrence_rule=task.recurrence_rule,
                parent_task_id=task.id
            )
            
            try:
                new_task = await create_task(
                    db,
                    data=task_data,
                    tenant_id=task.tenant_id,
                    created_by=task.assigned_to or task.created_by
                )
                created_count += 1
                logger.info(f"[SCHEDULER] Created recurring task {new_task.id} from parent {task.id}")
            except Exception as e:
                logger.error(f"[SCHEDULER] Failed to create recurring task from {task.id}: {e}")
        
        logger.info(f"[SCHEDULER] Created {created_count} recurring task instances.")


@broker.task(schedule=[{"cron": "0 9 * * *"}]) # Run at 9 AM every day
async def send_payment_reminders():
    """Daily cron job to send payment reminders for invoices due soon."""
    from app.models.invoice import Invoice
    from app.models.customer import Customer
    from app.tasks.emails import send_email_task
    from sqlalchemy import select
    
    logger.info("[SCHEDULER] Sending payment reminders...")
    
    async with AsyncSessionLocal() as db:
        # Find invoices due in 3, 7, and 14 days that are not paid
        today = datetime.now(timezone.utc).date()
        reminder_days = [3, 7, 14]
        
        for days in reminder_days:
            due_date = today + timedelta(days=days)
            stmt = select(Invoice).where(
                Invoice.status.in_(["Sent"]),
                Invoice.due_date == due_date,
                Invoice.is_deleted == False
            )
            result = await db.execute(stmt)
            invoices = result.scalars().all()
            
            for invoice in invoices:
                # Get customer details
                customer_stmt = select(Customer).where(Customer.id == invoice.customer_id)
                customer_result = await db.execute(customer_stmt)
                customer = customer_result.scalar_one_or_none()
                
                if customer and customer.email:
                    try:
                        customer_name = f"{customer.first_name or ''} {customer.last_name or ''}".strip() or "Customer"
                        subject = f"Payment Reminder: Invoice {invoice.invoice_number} due in {days} days"
                        body = f"""
                        Dear {customer_name},
                        
                        This is a friendly reminder that Invoice #{invoice.invoice_number} 
                        for ${invoice.total_amount:.2f} is due on {invoice.due_date}.
                        
                        Please ensure payment is made on time to avoid any late fees.
                        
                        Thank you for your business.
                        """
                        
                        await send_email_task.kiq(
                            to_email=customer.email,
                            subject=subject,
                            body=body,
                            tenant_id=str(invoice.tenant_id)
                        )
                        logger.info(f"[SCHEDULER] Sent payment reminder for invoice {invoice.invoice_number} to {customer.email}")
                    except Exception as e:
                        logger.error(f"[SCHEDULER] Failed to send payment reminder for invoice {invoice.invoice_number}: {e}")
        
        logger.info("[SCHEDULER] Payment reminders sent.")


@broker.task(schedule=[{"cron": "0 * * * *"}]) # Run every hour
async def send_scheduled_reports():
    """
    Hourly cron job delegating to the dedicated scheduled_reports task module.
    The real implementation (with proper HTML report generation) lives in
    app/tasks/scheduled_reports.py::dispatch_due_scheduled_reports().
    This wrapper calls it directly so scheduler.py remains the single source
    of all cron registrations — no double-sending occurs because
    dispatch_due_scheduled_reports itself only processes records with
    next_send_at <= now (idempotent check).
    """
    from app.tasks.scheduled_reports import dispatch_due_scheduled_reports
    await dispatch_due_scheduled_reports()


@broker.task(schedule=[{"cron": "0 10 * * *"}]) # Run at 10 AM every day
async def check_rotting_deals():
    """Daily cron job to flag deals that have been in the same stage too long."""
    from app.models.deal import Deal
    from app.services.notification_service import create_notification
    from datetime import timedelta
    
    logger.info("[SCHEDULER] Checking for rotting deals...")
    
    async with AsyncSessionLocal() as db:
        # Default threshold: 30 days in same stage (configurable per tenant in future)
        rotting_threshold = timedelta(days=30)
        threshold_date = datetime.now(timezone.utc) - rotting_threshold
        
        # Find deals where stage_changed_at is older than threshold and stage is still open
        stmt = select(Deal).where(
            Deal.stage_changed_at < threshold_date,
            Deal.stage.in_(["New", "Contacted", "Qualified", "Proposal", "Negotiation"]),
            Deal.is_deleted == False
        )
        result = await db.execute(stmt)
        deals = result.scalars().all()
        
        flagged_count = 0
        for deal in deals:
            try:
                # Notify the deal owner
                if deal.owner_id:
                    await create_notification(
                        db,
                        tenant_id=deal.tenant_id,
                        user_id=deal.owner_id,
                        type="rotting_deal",
                        message=f"Deal '{deal.name}' has been in '{deal.stage}' stage for over 30 days",
                        action_url=f"/deals/{deal.id}",
                        created_by=None,  # System notification
                    )
                
                flagged_count += 1
                logger.info(f"[SCHEDULER] Flagged rotting deal {deal.id} - {deal.name}")
            except Exception as e:
                logger.error(f"[SCHEDULER] Failed to flag rotting deal {deal.id}: {e}")
        
        logger.info(f"[SCHEDULER] Flagged {flagged_count} rotting deals.")


@broker.task(schedule=[{"cron": "0 */30 * * *"}]) # Run every 30 minutes
async def check_sla_breached_tickets():
    """Cron job to check for tickets whose SLA has silently breached."""
    from app.models.ticket import Ticket
    from app.services.automation_service import evaluate_trigger
    
    logger.info("[SCHEDULER] Checking for SLA-breached tickets...")
    
    async with AsyncSessionLocal() as db:
        now = datetime.now(timezone.utc)
        # Find tickets where SLA due date has passed but sla_breached flag is still False
        stmt = select(Ticket).where(
            Ticket.sla_due_date < now,
            Ticket.sla_breached == False,
            Ticket.is_deleted == False
        )
        result = await db.execute(stmt)
        tickets = result.scalars().all()
        
        breached_count = 0
        for ticket in tickets:
            try:
                # Set sla_breached flag
                ticket.sla_breached = True
                await db.commit()
                
                # Fire automation trigger
                await evaluate_trigger(
                    db,
                    tenant_id=ticket.tenant_id,
                    trigger_event="sla_breached",
                    trigger_payload={
                        "ticket_id": str(ticket.id),
                        "ticket_number": ticket.ticket_number,
                        "subject": ticket.subject,
                        "priority": ticket.priority,
                        "customer_id": str(ticket.customer_id) if ticket.customer_id else None,
                    },
                )
                
                breached_count += 1
                logger.info(f"[SCHEDULER] Flagged SLA breach for ticket {ticket.ticket_number}")
            except Exception as e:
                logger.error(f"[SCHEDULER] Failed to flag SLA breach for ticket {ticket.id}: {e}")
                await db.rollback()
        
        logger.info(f"[SCHEDULER] Flagged {breached_count} SLA-breached tickets.")


@broker.task(schedule=[{"cron": "0 * * * *"}]) # Run every hour
async def check_overdue_tasks():
    """Hourly cron job to check for overdue tasks and fire automation triggers."""
    from app.models.task import Task
    from app.services.automation_service import evaluate_trigger
    
    logger.info("[SCHEDULER] Checking for overdue tasks...")
    
    async with AsyncSessionLocal() as db:
        now = datetime.now(timezone.utc)
        
        # Find tasks where due_date has passed, status is not Completed/Cancelled, and not already flagged
        stmt = select(Task).where(
            Task.due_date < now,
            Task.status.notin_(["Completed", "Cancelled"]),
            Task.is_deleted == False
        )
        result = await db.execute(stmt)
        tasks = result.scalars().all()
        
        overdue_count = 0
        for task in tasks:
            try:
                # Fire automation trigger for overdue task
                await evaluate_trigger(
                    db,
                    tenant_id=task.tenant_id,
                    trigger_event="task_overdue",
                    payload={
                        "task_id": str(task.id),
                        "title": task.title,
                        "due_date": task.due_date.isoformat() if task.due_date else None,
                        "assigned_to": str(task.assigned_to) if task.assigned_to else None,
                    },
                )
                
                overdue_count += 1
                logger.info(f"[SCHEDULER] Flagged overdue task {task.id} - {task.title}")
            except Exception as e:
                logger.error(f"[SCHEDULER] Failed to flag overdue task {task.id}: {e}")
        
        logger.info(f"[SCHEDULER] Flagged {overdue_count} overdue tasks.")

