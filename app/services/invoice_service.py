"""
InvoiceService — Business logic for Invoices and Payments.
"""
import uuid
import logging
import io
from decimal import Decimal
from datetime import datetime, timezone
from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.repository import GenericRepository
from app.models.invoice import Invoice
from app.models.payment import Payment
from app.models.line_item import LineItem
from app.schemas.invoice import InvoiceCreate, InvoiceUpdate, InvoiceStatusUpdate, PaymentCreate
from app.services.customer_service import get_customer
from app.services.quotation_service import get_quotation, get_quotation_line_items
from app.services.product_service import get_product
from app.core.config import settings

logger = logging.getLogger(__name__)
invoice_repo = GenericRepository(Invoice)
payment_repo = GenericRepository(Payment)


async def _generate_invoice_number(db: AsyncSession, tenant_id: uuid.UUID) -> str:
    from app.services.document_number_service import generate_document_number
    return await generate_document_number(
        db, tenant_id=tenant_id, prefix="INV",
        model_class=Invoice, number_field="invoice_number"
    )


def _initial_next_invoice_date(recurrence_rule: str | None):
    """
    Compute the first next_invoice_date for a new recurring invoice.
    Returns None for non-recurring invoices.

    - weekly  → today + 7 days
    - yearly  → today + 1 year
    - monthly → today + 1 month (default for any non-null rule)
    """
    if not recurrence_rule:
        return None

    from datetime import date
    import calendar

    today = date.today()
    rule = recurrence_rule.lower()

    if rule == "weekly":
        from datetime import timedelta
        return today + timedelta(weeks=1)

    if rule == "yearly":
        try:
            return today.replace(year=today.year + 1)
        except ValueError:
            # Feb 29 in non-leap year → Feb 28
            return today.replace(year=today.year + 1, day=28)

    # Default: monthly
    month = today.month % 12 + 1
    year = today.year + (1 if today.month == 12 else 0)
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, min(today.day, last_day))


async def create_invoice(
    db: AsyncSession,
    *,
    data: InvoiceCreate,
    tenant_id: uuid.UUID,
    created_by: uuid.UUID,
) -> Invoice:
    # Validate customer
    await get_customer(db, customer_id=data.customer_id, tenant_id=tenant_id)

    # Validate quotation if provided
    if data.quotation_id:
        await get_quotation(db, quotation_id=data.quotation_id, tenant_id=tenant_id)

    discount = Decimal(str(data.discount_amount))
    
    # Retry logic for document number collision handling
    from sqlalchemy.exc import IntegrityError
    MAX_RETRIES = 3
    
    for attempt in range(MAX_RETRIES):
        try:
            invoice_number = await _generate_invoice_number(db, tenant_id)
            
            invoice = await invoice_repo.create(
                db,
                obj_in={
                    "invoice_number": invoice_number,
                    "customer_id": data.customer_id,
                    "quotation_id": data.quotation_id,
                    "deal_id": data.deal_id,
                    "due_date": data.due_date,
                    "discount_amount": float(discount),
                    "status": "Draft",
                    "recurrence_rule": data.recurrence_rule,
                    # Set the initial next_invoice_date so the daily cron can find this invoice.
                    # For monthly/yearly rules: first recurrence is one period from today.
                    # For weekly: 7 days from today.
                    # Non-recurring invoices leave this NULL.
                    "next_invoice_date": _initial_next_invoice_date(data.recurrence_rule),
                },
                tenant_id=tenant_id,
                created_by=created_by,
            )
            # If successful, break out of retry loop
            break
            
        except IntegrityError as e:
            # Check if the error is due to invoice_number unique constraint
            if "invoice_number" in str(e) or "uix_invoice_tenant_number" in str(e):
                logger.warning(f"Invoice number collision on attempt {attempt + 1}, retrying...")
                await db.rollback()
                continue
            else:
                # Other integrity error, re-raise
                raise
        except Exception as e:
            logger.error(f"Error creating invoice: {e}")
            raise

    line_items = []
    subtotal = Decimal("0.0")
    tax_amount = Decimal("0.0")

    # If line items are provided, build them. 
    # Otherwise, if it's from a quotation, clone the quotation's line items.
    if data.line_items and len(data.line_items) > 0:
        for item_in in data.line_items:
            unit_price = Decimal(str(item_in.unit_price))
            tax_rate = Decimal(str(item_in.tax_rate))
            qty = Decimal(str(item_in.quantity))
            item_name = item_in.item_name

            if item_in.product_service_id:
                product = await get_product(db, product_id=item_in.product_service_id, tenant_id=tenant_id)
                item_name = item_in.item_name or product.name
                if item_in.unit_price == 0.0:
                    unit_price = Decimal(str(product.unit_price))
                if item_in.tax_rate == 0.0:
                    tax_rate = Decimal(str(product.tax_rate))

            line_total = qty * unit_price
            line_tax = line_total * tax_rate

            li = LineItem(
                tenant_id=tenant_id,
                created_by=created_by,
                parent_type="Invoice",
                parent_id=invoice.id,
                product_service_id=item_in.product_service_id,
                item_name_snapshot=item_name,
                quantity=float(qty),
                unit_price_snapshot=float(unit_price),
                tax_rate_snapshot=float(tax_rate),
                line_total=float(line_total),
            )
            line_items.append(li)
            subtotal += line_total
            tax_amount += line_tax

    elif data.quotation_id:
        # Clone line items from quotation
        quote_items = await get_quotation_line_items(db, quotation_id=data.quotation_id, tenant_id=tenant_id)
        if not quote_items:
            raise HTTPException(status_code=400, detail="The linked quotation has no line items.")
        
        for q_item in quote_items:
            li = LineItem(
                tenant_id=tenant_id,
                created_by=created_by,
                parent_type="Invoice",
                parent_id=invoice.id,
                product_service_id=q_item.product_service_id,
                item_name_snapshot=q_item.item_name_snapshot,
                quantity=q_item.quantity,
                unit_price_snapshot=q_item.unit_price_snapshot,
                tax_rate_snapshot=q_item.tax_rate_snapshot,
                line_total=q_item.line_total,
            )
            line_items.append(li)
            
            line_total = Decimal(str(q_item.line_total))
            tax_rate = Decimal(str(q_item.tax_rate_snapshot))
            subtotal += line_total
            tax_amount += (line_total * tax_rate)
    else:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invoice must have line items or be created from a quotation."
        )

    total_amount = subtotal - discount + tax_amount

    invoice.subtotal = float(subtotal)
    invoice.tax_amount = float(tax_amount)
    invoice.total_amount = float(total_amount)

    for li in line_items:
        db.add(li)

    try:
        await db.commit()
        await db.refresh(invoice)
    except Exception as exc:
        await db.rollback()
        raise exc

    logger.info(f"Invoice {invoice_number} created by {created_by} in tenant {tenant_id}")

    # Fire automation trigger
    try:
        from app.services.automation_service import evaluate_trigger
        # Look up customer email for the send_email action recipient
        customer_email = None
        try:
            from app.models.customer import Customer
            from sqlalchemy import select as _select
            _cr = await db.execute(_select(Customer).where(Customer.id == invoice.customer_id))
            _cust = _cr.scalar_one_or_none()
            if _cust:
                customer_email = _cust.email
        except Exception:
            pass
        await evaluate_trigger(
            db,
            tenant_id=tenant_id,
            trigger_event="invoice_created",
            payload={
                "entity_type": "Invoice",
                "entity_id": str(invoice.id),
                "invoice_id": str(invoice.id),
                "invoice_number": invoice.invoice_number,
                "total_amount": float(invoice.total_amount),
                "customer_id": str(invoice.customer_id),
                "email": customer_email or "",
                "owner_email": customer_email or "",
            },
        )
    except Exception as exc:
        logger.warning(f"[AUTOMATION] invoice_created trigger failed: {exc}")

    return invoice


async def list_invoices(
    db: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    skip: int = 0,
    limit: int = 50,
    status: str | None = None,
    customer_id: uuid.UUID | None = None,
    search: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    date_field: str | None = None,
) -> tuple[list[Invoice], int]:
    """
    List invoices with optional filters and search.
    Filters: status, customer_id
    Search: searches across invoice_number
    """
    filters = {}
    if status:
        filters["status"] = status
    else:
        # By default, exclude Archived invoices from the list
        filters["status__neq"] = "Archived"
    if customer_id:
        filters["customer_id"] = customer_id

    # Build search filter if provided
    search_filter = None
    if search:
        search_filter = Invoice.invoice_number.ilike(f"%{search}%")

    # Date range filtering
    date_filter = None
    if start_date or end_date:
        from datetime import datetime, timedelta
        try:
            if date_field == 'due_date':
                # due_date is a Date column — compare inclusively
                if start_date:
                    sd = datetime.strptime(start_date, '%Y-%m-%d').date()
                    date_filter = Invoice.due_date >= sd
                if end_date:
                    ed = datetime.strptime(end_date, '%Y-%m-%d').date()
                    if date_filter is None:
                        date_filter = Invoice.due_date <= ed
                    else:
                        date_filter = date_filter & (Invoice.due_date <= ed)
            else:
                # Default: created_at (datetime) — include full end date
                if start_date:
                    sd = datetime.strptime(start_date, '%Y-%m-%d')
                    date_filter = Invoice.created_at >= sd
                if end_date:
                    ed = datetime.strptime(end_date, '%Y-%m-%d') + timedelta(days=1)
                    if date_filter is None:
                        date_filter = Invoice.created_at < ed
                    else:
                        date_filter = date_filter & (Invoice.created_at < ed)
        except ValueError:
            logger.warning(f"Invalid date format for invoices filter: start_date={start_date}, end_date={end_date}")

    # Combine search and date filters
    if search_filter is not None and date_filter is not None:
        combined_filter = search_filter & date_filter
    elif search_filter is not None:
        combined_filter = search_filter
    else:
        combined_filter = date_filter

    return await invoice_repo.list(
        db,
        tenant_id=tenant_id,
        skip=skip,
        limit=limit,
        filters=filters,
        search_filter=combined_filter,
    )


async def get_invoice(
    db: AsyncSession,
    *,
    invoice_id: uuid.UUID,
    tenant_id: uuid.UUID,
) -> Invoice:
    return await invoice_repo.get_or_404(db, id=invoice_id, tenant_id=tenant_id)


async def update_invoice(
    db: AsyncSession,
    *,
    invoice_id: uuid.UUID,
    tenant_id: uuid.UUID,
    data: InvoiceUpdate,
    updated_by: uuid.UUID,
    expected_version: int,
) -> Invoice:
    """Update an invoice with partial data."""
    invoice = await get_invoice(db, invoice_id=invoice_id, tenant_id=tenant_id)
    
    # Build update dict with only provided fields
    update_data = {}
    if data.customer_id is not None:
        await get_customer(db, customer_id=data.customer_id, tenant_id=tenant_id)
        update_data["customer_id"] = data.customer_id
    if data.quotation_id is not None:
        await get_quotation(db, quotation_id=data.quotation_id, tenant_id=tenant_id)
        update_data["quotation_id"] = data.quotation_id
    if data.deal_id is not None:
        update_data["deal_id"] = data.deal_id
    if data.due_date is not None:
        update_data["due_date"] = data.due_date
    if data.discount_amount is not None:
        update_data["discount_amount"] = float(Decimal(str(data.discount_amount)))
    if data.recurrence_rule is not None:
        update_data["recurrence_rule"] = data.recurrence_rule
        update_data["next_invoice_date"] = _initial_next_invoice_date(data.recurrence_rule)
    
    # Handle line items update if provided
    if data.line_items is not None:
        # Delete existing line items
        await db.execute(
            select(LineItem).where(
                LineItem.tenant_id == tenant_id,
                LineItem.parent_type == "Invoice",
                LineItem.parent_id == invoice_id,
            )
        )
        existing_items = await get_invoice_line_items(db, invoice_id=invoice_id, tenant_id=tenant_id)
        for item in existing_items:
            item.is_deleted = True
            item.deleted_by = updated_by
            item.deleted_at = datetime.now(timezone.utc)
        
        # Create new line items
        line_items = []
        subtotal = Decimal("0.0")
        tax_amount = Decimal("0.0")
        
        for item_in in data.line_items:
            unit_price = Decimal(str(item_in.unit_price))
            tax_rate = Decimal(str(item_in.tax_rate))
            qty = Decimal(str(item_in.quantity))
            item_name = item_in.item_name

            if item_in.product_service_id:
                product = await get_product(db, product_id=item_in.product_service_id, tenant_id=tenant_id)
                item_name = item_in.item_name or product.name
                if item_in.unit_price == 0.0:
                    unit_price = Decimal(str(product.unit_price))
                if item_in.tax_rate == 0.0:
                    tax_rate = Decimal(str(product.tax_rate))

            line_total = qty * unit_price
            line_tax = line_total * tax_rate

            li = LineItem(
                tenant_id=tenant_id,
                created_by=updated_by,
                parent_type="Invoice",
                parent_id=invoice.id,
                product_service_id=item_in.product_service_id,
                item_name_snapshot=item_name,
                quantity=float(qty),
                unit_price_snapshot=float(unit_price),
                tax_rate_snapshot=float(tax_rate),
                line_total=float(line_total),
            )
            line_items.append(li)
            subtotal += line_total
            tax_amount += line_tax
        
        for li in line_items:
            db.add(li)
        
        discount = Decimal(str(invoice.discount_amount))
        total_amount = subtotal - discount + tax_amount
        update_data["subtotal"] = float(subtotal)
        update_data["tax_amount"] = float(tax_amount)
        update_data["total_amount"] = float(total_amount)
    
    if update_data:
        updated_invoice = await invoice_repo.update(
            db,
            id=invoice_id,
            tenant_id=tenant_id,
            obj_in=update_data,
            updated_by=updated_by,
            expected_version=expected_version,
        )
        return updated_invoice
    
    return invoice


async def get_invoice_line_items(
    db: AsyncSession,
    *,
    invoice_id: uuid.UUID,
    tenant_id: uuid.UUID,
) -> list[LineItem]:
    result = await db.execute(
        select(LineItem).where(
            LineItem.tenant_id == tenant_id,
            LineItem.parent_type == "Invoice",
            LineItem.parent_id == invoice_id,
            LineItem.is_deleted == False,
        )
    )
    return list(result.scalars().all())


async def get_invoice_payments(
    db: AsyncSession,
    *,
    invoice_id: uuid.UUID,
    tenant_id: uuid.UUID,
) -> list[Payment]:
    result = await db.execute(
        select(Payment).where(
            Payment.tenant_id == tenant_id,
            Payment.invoice_id == invoice_id,
            Payment.is_deleted == False,
        ).order_by(Payment.payment_date.desc())
    )
    return list(result.scalars().all())


async def update_invoice_status(
    db: AsyncSession,
    *,
    invoice_id: uuid.UUID,
    tenant_id: uuid.UUID,
    data: InvoiceStatusUpdate,
    updated_by: uuid.UUID,
) -> Invoice:
    updated_invoice = await invoice_repo.update(
        db,
        id=invoice_id,
        tenant_id=tenant_id,
        obj_in={"status": data.status},
        updated_by=updated_by,
        expected_version=data.expected_version,
    )

    # Fire automation trigger when invoice status changes to "Sent"
    if data.status == "Sent":
        try:
            from app.services.automation_service import evaluate_trigger
            await evaluate_trigger(
                db,
                tenant_id=tenant_id,
                trigger_event="invoice_sent",
                payload={
                    "entity_type": "Invoice",
                    "entity_id": str(invoice_id),
                    "invoice_number": updated_invoice.invoice_number,
                },
            )
        except Exception as exc:
            logger.warning(f"[AUTOMATION] invoice_sent trigger failed to enqueue: {exc}")

    # Fire notification when invoice becomes Overdue
    if data.status == "Overdue":
        try:
            from app.services.notification_service import create_notification
            # Notify the customer owner about overdue invoice
            if updated_invoice.customer_id:
                # Get customer to find owner
                from app.models.customer import Customer
                from sqlalchemy import select
                result = await db.execute(
                    select(Customer).where(
                        Customer.id == updated_invoice.customer_id,
                        Customer.tenant_id == tenant_id,
                        Customer.is_deleted == False,
                    )
                )
                customer = result.scalar_one_or_none()
                if customer and customer.owner_id:
                    await create_notification(
                        db,
                        tenant_id=tenant_id,
                        user_id=customer.owner_id,
                        type="invoice_overdue",
                        message=f"Invoice {updated_invoice.invoice_number} is overdue",
                        action_url=f"/invoices/{invoice_id}",
                        created_by=updated_by,
                    )
        except Exception as exc:
            logger.warning(f"[NOTIFICATION] invoice_overdue notification failed: {exc}")

    # Fire invoice_overdue automation trigger (fresh session to avoid transaction conflicts)
    if data.status == "Overdue":
        try:
            import asyncio as _asyncio
            _inv_id = str(invoice_id)
            _ten_id = str(tenant_id)
            _asyncio.create_task(_fire_invoice_overdue_trigger_fresh(_inv_id, _ten_id))
        except Exception as exc:
            logger.warning(f"[AUTOMATION] invoice_overdue trigger failed: {exc}")

    return updated_invoice


async def record_payment(
    db: AsyncSession,
    *,
    invoice_id: uuid.UUID,
    tenant_id: uuid.UUID,
    data: PaymentCreate,
    created_by: uuid.UUID,
) -> tuple[Payment, Invoice]:
    """
    Atomically records a payment, updates invoice amount_paid,
    and transitions the invoice status if fully paid.
    Uses expected_version on the invoice for optimistic locking.
    """
    invoice = await get_invoice(db, invoice_id=invoice_id, tenant_id=tenant_id)
    
    if invoice.version != data.expected_version:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Conflict: invoice was updated by another user. Please refresh.",
        )

    amount = Decimal(str(data.amount))
    amount_paid = Decimal(str(invoice.amount_paid))
    total_amount = Decimal(str(invoice.total_amount))

    if amount <= 0:
        raise HTTPException(status_code=400, detail="Payment amount must be greater than zero.")
    if (amount_paid + amount) > total_amount:
        raise HTTPException(
            status_code=400, 
            detail=f"Payment exceeds remaining balance. Remaining: {total_amount - amount_paid}"
        )

    # Create payment record
    payment = Payment(
        tenant_id=tenant_id,
        created_by=created_by,
        invoice_id=invoice_id,
        amount=float(amount),
        payment_date=data.payment_date or datetime.now(timezone.utc),
        payment_method=data.payment_method,
        transaction_id=data.transaction_id,
        notes=data.notes,
    )
    db.add(payment)

    # Update invoice totals and status
    new_amount_paid = amount_paid + amount
    invoice.amount_paid = float(new_amount_paid)
    invoice.updated_by = created_by
    invoice.updated_at = datetime.now(timezone.utc)
    invoice.version = invoice.version + 1  # Increment version for optimistic lock consistency
    
    if new_amount_paid == total_amount:
        invoice.status = "Paid"
    else:
        invoice.status = "Partial"

    try:
        await db.commit()
        await db.refresh(payment)
        await db.refresh(invoice)
    except Exception as exc:
        await db.rollback()
        raise exc

    return payment, invoice


async def generate_pdf(
    db: AsyncSession,
    *,
    invoice_id: uuid.UUID,
    tenant_id: uuid.UUID,
    requested_by: uuid.UUID,
) -> str:
    from app.services.pdf_service import generate_pdf_from_html, build_invoice_html

    invoice = await get_invoice(db, invoice_id=invoice_id, tenant_id=tenant_id)
    line_items = await get_invoice_line_items(db, invoice_id=invoice_id, tenant_id=tenant_id)

    # Get currency symbol
    currency = getattr(invoice, 'currency', 'USD')
    currency_symbols = {
        'USD': '$',
        'EUR': '€',
        'GBP': '£',
        'INR': '₹',
        'AUD': 'A$',
        'CAD': 'C$',
    }
    currency_symbol = currency_symbols.get(currency, '$')

    rows = "".join(
        f"<tr><td>{li.item_name_snapshot}</td><td>{li.quantity}</td>"
        f"<td>{currency_symbol}{li.unit_price_snapshot}</td><td>{currency_symbol}{li.line_total}</td></tr>"
        for li in line_items
    )
    
    html = build_invoice_html(
        invoice_number=invoice.invoice_number,
        status=invoice.status,
        due_date=str(invoice.due_date) if invoice.due_date else None,
        rows=rows,
        subtotal=float(invoice.subtotal),
        discount_amount=float(invoice.discount_amount),
        tax_amount=float(invoice.tax_amount),
        total_amount=float(invoice.total_amount),
        amount_paid=float(invoice.amount_paid),
        currency=getattr(invoice, 'currency', 'USD'),
    )

    bucket = "invoices"
    object_name = f"{tenant_id}/{invoice.invoice_number}.pdf"
    
    presigned_url = await generate_pdf_from_html(html, bucket, object_name, tenant_id)
    
    invoice.pdf_path = f"{bucket}/{object_name}"
    await db.commit()
    
    logger.info(f"PDF generated for invoice {invoice.invoice_number} by {requested_by}")
    return presigned_url


async def _fire_invoice_overdue_trigger_fresh(invoice_id: str, tenant_id: str) -> None:
    """
    Fire invoice_overdue automation trigger using a FRESH DB session.
    Avoids asyncpg 'another operation is in progress' during test teardown rollback.
    """
    try:
        from app.db.session import AsyncSessionLocal
        from app.services.automation_service import evaluate_trigger
        from app.models.invoice import Invoice
        from app.models.customer import Customer
        from sqlalchemy import select
        import uuid as _uuid

        iid = _uuid.UUID(invoice_id)
        tid = _uuid.UUID(tenant_id)

        async with AsyncSessionLocal() as fresh_db:
            inv_res = await fresh_db.execute(
                select(Invoice).where(Invoice.id == iid, Invoice.is_deleted == False)
            )
            inv = inv_res.scalar_one_or_none()
            if not inv:
                return

            customer_email = None
            if inv.customer_id:
                c_res = await fresh_db.execute(
                    select(Customer).where(Customer.id == inv.customer_id)
                )
                cust = c_res.scalar_one_or_none()
                if cust:
                    customer_email = cust.email

            await evaluate_trigger(
                fresh_db, tenant_id=tid,
                trigger_event="invoice_overdue",
                payload={
                    "entity_type": "Invoice",
                    "entity_id": str(inv.id),
                    "invoice_number": inv.invoice_number,
                    "total_amount": float(inv.total_amount),
                    "amount_due": float(inv.total_amount - inv.amount_paid),
                    "due_date": str(inv.due_date) if inv.due_date else "",
                    "customer_id": str(inv.customer_id),
                    "email": customer_email or "",
                    "owner_email": customer_email or "",
                },
            )
    except Exception as exc:
        import logging as _log
        _log.getLogger(__name__).warning(f"[AUTOMATION] invoice_overdue trigger failed: {exc}")
