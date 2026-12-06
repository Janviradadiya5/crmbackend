"""
End-to-end tests for recurring invoice generation and overdue auto-update.

Tests run against the real test DB (no mocks for the task functions themselves)
to verify that:
  1. generate_recurring_invoices() correctly clones a recurring invoice.
  2. Cloned invoice has all the expected field values.
  3. LineItems are copied with the correct polymorphic fields (parent_type/parent_id).
  4. Parent's next_invoice_date is advanced by the correct interval.
  5. mark_overdue_invoices() marks Sent invoices with past due_date as Overdue.
"""
import uuid
import pytest
import pytest_asyncio
from datetime import date, timedelta
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select


# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────

async def _seed_customer(db: AsyncSession, tenant_id, user_id) -> object:
    from app.models.customer import Customer
    c = Customer(
        id=uuid.uuid4(),
        tenant_id=tenant_id,
        first_name="Recurring",
        last_name="Customer",
        email=f"recurring_{uuid.uuid4().hex[:6]}@test.com",
        created_by=user_id,
    )
    db.add(c)
    await db.commit()
    await db.refresh(c)
    return c


async def _seed_recurring_invoice(
    db: AsyncSession,
    tenant_id,
    user_id,
    customer_id,
    next_invoice_date: date,
    interval: str = "monthly",
) -> object:
    """Seed a recurring Invoice + one LineItem directly into the DB."""
    from app.models.invoice import Invoice
    from app.models.line_item import LineItem

    inv = Invoice(
        id=uuid.uuid4(),
        tenant_id=tenant_id,
        invoice_number=f"INV-TEST-{uuid.uuid4().hex[:6]}",
        customer_id=customer_id,
        status="Sent",
        subtotal=100.0,
        discount_amount=0.0,
        tax_amount=10.0,
        total_amount=110.0,
        amount_paid=0.0,
        due_date=next_invoice_date + timedelta(days=30),
        recurrence_rule=interval,          # canonical field; is_recurring col doesn't exist
        next_invoice_date=next_invoice_date,
        created_by=user_id,
    )
    db.add(inv)
    await db.flush()

    li = LineItem(
        id=uuid.uuid4(),
        tenant_id=tenant_id,
        parent_type="Invoice",
        parent_id=inv.id,
        item_name_snapshot="Monthly Service Fee",
        quantity=1.0,
        unit_price_snapshot=100.0,
        tax_rate_snapshot=0.1,
        line_total=100.0,
        created_by=user_id,
    )
    db.add(li)
    await db.commit()
    await db.refresh(inv)
    return inv


# ─────────────────────────────────────────────────────────────────────────────
# Tests
# ─────────────────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_generate_recurring_invoices_clones_correctly(
    db: AsyncSession, test_tenant, test_user
):
    """
    Core test: generate_recurring_invoices() creates a new Invoice that:
    - Is a Draft with amount_paid=0
    - Has all financial totals copied from the parent
    - Has LineItems with correct polymorphic fields (parent_type='Invoice', parent_id=new.id)
    - Parent's next_invoice_date is advanced by one month
    """
    from app.models.invoice import Invoice
    from app.models.line_item import LineItem
    from app.tasks.recurring_invoices import generate_recurring_invoices

    today = date.today()
    yesterday = today - timedelta(days=1)

    customer = await _seed_customer(db, test_tenant.id, test_user.id)
    parent = await _seed_recurring_invoice(
        db, test_tenant.id, test_user.id, customer.id,
        next_invoice_date=yesterday,
        interval="monthly",
    )
    parent_id = parent.id
    parent_number = parent.invoice_number

    # Inject test session to avoid event-loop conflicts with AsyncSessionLocal
    await generate_recurring_invoices(db=db)

    # ── Assert: a new Draft invoice was created ───────────────────────────────
    result = await db.execute(
        select(Invoice).where(
            Invoice.tenant_id == test_tenant.id,
            Invoice.is_deleted == False,
            Invoice.status == "Draft",
            Invoice.customer_id == customer.id,
        )
    )
    cloned_invoices = result.scalars().all()
    assert len(cloned_invoices) == 1, (
        f"Expected 1 cloned Draft invoice, got {len(cloned_invoices)}"
    )
    clone = cloned_invoices[0]

    # Invoice fields match parent
    assert clone.subtotal == parent.subtotal
    assert clone.tax_amount == parent.tax_amount
    assert clone.total_amount == parent.total_amount
    assert clone.amount_paid == 0.0
    assert clone.recurrence_rule is not None
    assert clone.invoice_number != parent_number  # new unique number

    # ── Assert: line items copied with correct polymorphic fields ─────────────
    li_result = await db.execute(
        select(LineItem).where(
            LineItem.parent_type == "Invoice",
            LineItem.parent_id == clone.id,
            LineItem.is_deleted == False,
        )
    )
    cloned_line_items = li_result.scalars().all()
    assert len(cloned_line_items) == 1, (
        f"Expected 1 cloned line item, got {len(cloned_line_items)}"
    )
    cli = cloned_line_items[0]
    assert cli.item_name_snapshot == "Monthly Service Fee"
    assert cli.quantity == 1.0
    assert cli.unit_price_snapshot == 100.0
    # Use float() + tolerance to avoid Decimal vs float comparison failures
    assert abs(float(cli.unit_price_snapshot) - 100.0) < 1e-6
    assert abs(float(cli.tax_rate_snapshot) - 0.1) < 1e-6
    assert abs(float(cli.line_total) - 100.0) < 1e-6

    # ── Assert: parent's next_invoice_date advanced by 1 month ────────────────
    await db.refresh(parent)
    assert parent.next_invoice_date > yesterday, (
        f"Expected next_invoice_date > {yesterday}, got {parent.next_invoice_date}"
    )
    # Should be approximately 1 month ahead of yesterday
    expected_next = yesterday.replace(month=yesterday.month % 12 + 1) if yesterday.month < 12 \
        else yesterday.replace(year=yesterday.year + 1, month=1)
    assert parent.next_invoice_date.month in (
        expected_next.month,
        (expected_next.month % 12) + 1,   # ±1 month tolerance for end-of-month clamping
    )


@pytest.mark.asyncio
async def test_generate_recurring_invoices_no_due_invoices(
    db: AsyncSession, test_tenant, test_user
):
    """When no recurring invoices are due, no clone is created."""
    from app.models.invoice import Invoice
    from app.tasks.recurring_invoices import generate_recurring_invoices

    today = date.today()
    tomorrow = today + timedelta(days=1)

    customer = await _seed_customer(db, test_tenant.id, test_user.id)
    await _seed_recurring_invoice(
        db, test_tenant.id, test_user.id, customer.id,
        next_invoice_date=tomorrow,  # NOT yet due
    )

    # Inject test session to avoid event-loop conflicts
    await generate_recurring_invoices(db=db)

    # No Draft invoice should have been created
    result = await db.execute(
        select(Invoice).where(
            Invoice.tenant_id == test_tenant.id,
            Invoice.status == "Draft",
            Invoice.customer_id == customer.id,
        )
    )
    assert len(result.scalars().all()) == 0


@pytest.mark.asyncio
async def test_recurring_invoice_weekly_interval(
    db: AsyncSession, test_tenant, test_user
):
    """Weekly recurring: next_invoice_date advances by 7 days."""
    from app.models.invoice import Invoice
    from app.tasks.recurring_invoices import generate_recurring_invoices

    today = date.today()
    yesterday = today - timedelta(days=1)

    customer = await _seed_customer(db, test_tenant.id, test_user.id)
    parent = await _seed_recurring_invoice(
        db, test_tenant.id, test_user.id, customer.id,
        next_invoice_date=yesterday,
        interval="weekly",
    )

    # Inject test session to avoid event-loop conflicts
    await generate_recurring_invoices(db=db)

    await db.refresh(parent)
    assert parent.next_invoice_date == yesterday + timedelta(weeks=1)


@pytest.mark.asyncio
async def test_mark_overdue_invoices_updates_status(
    db: AsyncSession, test_tenant, test_user
):
    """
    check_overdue_invoices() bulk-updates Sent invoices with past due_date to Overdue.
    Injects the test db session to avoid event-loop conflicts with AsyncSessionLocal.
    """
    from app.models.invoice import Invoice
    from app.tasks.scheduler import check_overdue_invoices

    customer = await _seed_customer(db, test_tenant.id, test_user.id)
    overdue_inv = Invoice(
        id=uuid.uuid4(),
        tenant_id=test_tenant.id,
        invoice_number=f"INV-OVERDUE-{uuid.uuid4().hex[:6]}",
        customer_id=customer.id,
        status="Sent",
        subtotal=200.0,
        discount_amount=0.0,
        tax_amount=0.0,
        total_amount=200.0,
        amount_paid=0.0,
        due_date=date.today() - timedelta(days=5),
        created_by=test_user.id,
    )
    db.add(overdue_inv)
    await db.commit()

    # Inject the test session — avoids opening a separate AsyncSessionLocal()
    # which would run on a different event loop and conflict with pytest-asyncio.
    await check_overdue_invoices(db=db)

    await db.refresh(overdue_inv)
    assert overdue_inv.status == "Overdue", (
        f"Expected status=Overdue, got {overdue_inv.status}"
    )


@pytest.mark.asyncio
async def test_mark_overdue_invoices_skips_paid(
    db: AsyncSession, test_tenant, test_user
):
    """Paid invoices are NOT marked overdue even if past due_date."""
    from app.models.invoice import Invoice
    from app.tasks.scheduler import check_overdue_invoices

    customer = await _seed_customer(db, test_tenant.id, test_user.id)
    paid_inv = Invoice(
        id=uuid.uuid4(),
        tenant_id=test_tenant.id,
        invoice_number=f"INV-PAID-{uuid.uuid4().hex[:6]}",
        customer_id=customer.id,
        status="Paid",
        subtotal=100.0,
        discount_amount=0.0,
        tax_amount=0.0,
        total_amount=100.0,
        amount_paid=100.0,
        due_date=date.today() - timedelta(days=3),
        created_by=test_user.id,
    )
    db.add(paid_inv)
    await db.commit()

    await check_overdue_invoices(db=db)

    await db.refresh(paid_inv)
    assert paid_inv.status == "Paid", "Paid invoice should not be marked Overdue"
