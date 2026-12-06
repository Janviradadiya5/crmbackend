"""
Recurring Invoices task.

Responsibility: generate new invoice instances for recurring Invoice records
whose next_invoice_date <= today, clone their LineItems, and advance the
next_invoice_date.

The overdue-invoice job (mark + automation trigger + notification) lives
exclusively in app/tasks/scheduler.py::check_overdue_invoices() to avoid
duplicate processing. Do not add a second overdue job here.
"""
import uuid
import logging
from datetime import datetime, timezone, date, timedelta

from app.tasks.broker import broker
from app.db.session import AsyncSessionLocal

logger = logging.getLogger(__name__)

@broker.task(task_name="generate_recurring_invoices", schedule=[{"cron": "0 3 * * *"}])
async def generate_recurring_invoices(db=None) -> None:
    """
    Scans all recurring Invoice records whose next_invoice_date <= today.
    For each one:
      1. Clones the invoice (new invoice_number, status=Draft, amount_paid=0).
      2. Copies all LineItems using real polymorphic field names.
      3. Advances next_invoice_date by the recurring_interval.
    Runs daily at 3 AM via cron schedule.

    Accepts an optional `db` session for testability — when called from the
    TaskIQ worker, `db` is None and a fresh AsyncSessionLocal() is opened.
    Tests can inject their own session to avoid event-loop conflicts.
    """
    from sqlalchemy import select
    from app.models.invoice import Invoice
    from app.models.line_item import LineItem
    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def _session():
        if db is not None:
            yield db
        else:
            async with AsyncSessionLocal() as session:
                yield session

    today = date.today()
    logger.info(f"[RECURRING] Checking for recurring invoices to generate (today={today})")

    async with _session() as session:
        result = await session.execute(
            select(Invoice).where(
                Invoice.recurrence_rule.isnot(None),
                Invoice.next_invoice_date <= today,
                Invoice.is_deleted == False,
                Invoice.status.notin_(["Cancelled"]),
            )
        )
        due_invoices = result.scalars().all()

        if not due_invoices:
            logger.info("[RECURRING] No recurring invoices due today.")
            return

        logger.info(f"[RECURRING] Found {len(due_invoices)} recurring invoice(s) to process.")

        for parent in due_invoices:
            try:
                await _clone_recurring_invoice(session, parent)
            except Exception as exc:
                logger.error(
                    f"[RECURRING] Failed to clone invoice {parent.id}: {exc}",
                    exc_info=True,
                )
                continue

        await session.commit()
        logger.info(f"[RECURRING] Done processing {len(due_invoices)} recurring invoice(s).")


async def _clone_recurring_invoice(db, parent) -> None:
    """
    Clones a single recurring invoice:
    - Generates a new auto-incremented invoice number.
    - Creates a new Invoice row linked to the same customer/deal.
    - Copies LineItems using the REAL polymorphic field names:
        parent_type / parent_id / product_service_id / item_name_snapshot /
        unit_price_snapshot / tax_rate_snapshot / line_total
    - Advances the parent's next_invoice_date.
    """
    from sqlalchemy import select
    from app.models.invoice import Invoice
    from app.models.line_item import LineItem
    from app.services.document_number_service import generate_document_number

    # ── Generate new invoice number ───────────────────────────────────────────
    new_invoice_number = await generate_document_number(
        db,
        tenant_id=parent.tenant_id,
        prefix="INV",
        model_class=Invoice,
        number_field="invoice_number",
    )

    # ── Calculate new due_date ────────────────────────────────────────────────
    interval = (parent.recurrence_rule or "monthly").lower()   # use recurrence_rule; recurring_interval doesn't exist
    new_due_date = None
    if parent.due_date:
        if interval == "weekly":
            new_due_date = parent.due_date + timedelta(weeks=1)
        elif interval == "yearly":
            new_due_date = _add_years(parent.due_date, 1)
        else:
            new_due_date = _add_months(parent.due_date, 1)

    # ── Create new invoice shell ──────────────────────────────────────────────
    new_invoice = Invoice(
        tenant_id=parent.tenant_id,
        invoice_number=new_invoice_number,
        customer_id=parent.customer_id,
        deal_id=parent.deal_id,
        status="Draft",
        subtotal=parent.subtotal,
        discount_amount=parent.discount_amount,
        tax_amount=parent.tax_amount,
        total_amount=parent.total_amount,
        amount_paid=0.0,
        due_date=new_due_date,
        recurrence_rule=parent.recurrence_rule,
        # next_invoice_date on the CLONE intentionally left NULL —
        # the clone itself is not a new "parent" recurring series entry.
        # next_invoice_date is advanced on the PARENT below.
        created_by=parent.created_by,
        created_by_system=True,
    )
    db.add(new_invoice)
    await db.flush()  # Materialize new_invoice.id before using it in line items

    # ── Copy line items using real polymorphic field names ────────────────────
    # Real LineItem schema (from line_item.py model):
    #   parent_type / parent_id  — polymorphic FK (no DB-level constraint)
    #   product_service_id       — optional catalog reference
    #   item_name_snapshot       — immutable name at time of creation
    #   quantity                 — Numeric(15,3)
    #   unit_price_snapshot      — Numeric(15,2) immutable price
    #   tax_rate_snapshot        — Numeric(5,4) immutable tax rate
    #   line_total               — stored computed value: qty × unit_price
    line_items_result = await db.execute(
        select(LineItem).where(
            LineItem.parent_type == "Invoice",
            LineItem.parent_id == parent.id,
            LineItem.is_deleted == False,
        )
    )
    parent_line_items = line_items_result.scalars().all()

    for li in parent_line_items:
        new_li = LineItem(
            tenant_id=parent.tenant_id,
            parent_type="Invoice",
            parent_id=new_invoice.id,
            product_service_id=li.product_service_id,
            item_name_snapshot=li.item_name_snapshot,
            quantity=li.quantity,
            unit_price_snapshot=li.unit_price_snapshot,
            tax_rate_snapshot=li.tax_rate_snapshot,
            line_total=li.line_total,
            created_by=parent.created_by,
            created_by_system=True,
        )
        db.add(new_li)

    # ── Advance parent's next_invoice_date ───────────────────────────────────
    # Uses recurrence_rule (not the non-existent recurring_interval).
    # Advancing from the CURRENT next_invoice_date (not today) ensures no
    # drift — if the cron runs late, the next period is still correct.
    current_next = parent.next_invoice_date or date.today()

    if interval == "weekly":
        parent.next_invoice_date = current_next + timedelta(weeks=1)
    elif interval == "yearly":
        parent.next_invoice_date = _add_years(current_next, 1)
    else:
        parent.next_invoice_date = _add_months(current_next, 1)

    parent.updated_at = datetime.now(timezone.utc)

    logger.info(
        f"[RECURRING] Cloned invoice {parent.invoice_number} → {new_invoice_number}. "
        f"Copied {len(parent_line_items)} line item(s). "
        f"Next due: {parent.next_invoice_date}"
    )


# ── Date helpers ──────────────────────────────────────────────────────────────

def _add_months(d: date, months: int) -> date:
    """Add N months to a date, clamping to end-of-month."""
    month = d.month - 1 + months
    year = d.year + month // 12
    month = month % 12 + 1
    import calendar
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, min(d.day, last_day))


def _add_years(d: date, years: int) -> date:
    """Add N years to a date, handling Feb 29 edge case."""
    try:
        return d.replace(year=d.year + years)
    except ValueError:
        # Feb 29 → Feb 28 in non-leap year
        return d.replace(year=d.year + years, day=28)
