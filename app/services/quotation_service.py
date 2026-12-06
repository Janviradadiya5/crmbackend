"""
QuotationService — Business logic for Quotation management.

Key responsibilities:
  1. Create quotation + line items atomically in one transaction.
  2. Auto-calculate subtotal / tax_amount / total_amount.
  3. Enforce financial immutability (no patch on line items after creation).
  4. Status-only updates guarded by business rules.
  5. PDF generation via Gotenberg → MinIO → Presigned URL.
  6. Generate acceptance token for public customer-facing acceptance.
"""
import uuid
import logging
import secrets
from decimal import Decimal
from datetime import datetime, timezone, timedelta
from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.repository import GenericRepository
from app.models.quotation import Quotation
from app.models.line_item import LineItem
from app.schemas.quotation import QuotationCreate, QuotationStatusUpdate, LineItemInput
from app.services.customer_service import get_customer
from app.services.deal_service import get_deal
from app.services.product_service import get_product
from app.core.config import settings

logger = logging.getLogger(__name__)
quotation_repo = GenericRepository(Quotation)

# Statuses that are considered "locked" — no line-item or financial changes allowed
LOCKED_STATUSES = {"Sent", "Accepted", "Rejected", "Expired"}


async def _generate_quote_number(db: AsyncSession, tenant_id: uuid.UUID) -> str:
    """Generate next sequential quote number for this tenant: QT-{YYYY}-{NNNN}"""
    from app.services.document_number_service import generate_document_number
    return await generate_document_number(
        db, tenant_id=tenant_id, prefix="QT",
        model_class=Quotation, number_field="quote_number"
    )


async def _build_line_items(
    db: AsyncSession,
    tenant_id: uuid.UUID,
    quotation_id: uuid.UUID,
    created_by: uuid.UUID,
    line_item_inputs: list[LineItemInput],
) -> tuple[list[LineItem], Decimal, Decimal]:
    items = []
    subtotal = Decimal("0.0")
    tax_amount = Decimal("0.0")

    for item_in in line_item_inputs:
        unit_price = Decimal(str(item_in.unit_price))
        tax_rate = Decimal(str(item_in.tax_rate))
        qty = Decimal(str(item_in.quantity))
        item_name = item_in.item_name

        if item_in.product_service_id:
            product = await get_product(db, product_id=item_in.product_service_id, tenant_id=tenant_id)
            if not product.is_active:
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                                    detail=f"Product '{product.name}' is inactive and cannot be added to a quotation.")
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
            parent_type="Quotation",
            parent_id=quotation_id,
            product_service_id=item_in.product_service_id,
            item_name_snapshot=item_name,
            quantity=float(qty),
            unit_price_snapshot=float(unit_price),
            tax_rate_snapshot=float(tax_rate),
            line_total=float(line_total),
        )
        items.append(li)
        subtotal += line_total
        tax_amount += line_tax

    return items, subtotal, tax_amount


async def create_quotation(
    db: AsyncSession,
    *,
    data: QuotationCreate,
    tenant_id: uuid.UUID,
    created_by: uuid.UUID,
) -> Quotation:
    await get_customer(db, customer_id=data.customer_id, tenant_id=tenant_id)
    if data.deal_id:
        await get_deal(db, deal_id=data.deal_id, tenant_id=tenant_id)

    discount = Decimal(str(data.discount_amount))
    from sqlalchemy.exc import IntegrityError
    MAX_RETRIES = 3

    for attempt in range(MAX_RETRIES):
        try:
            quote_number = await _generate_quote_number(db, tenant_id)
            acceptance_token = secrets.token_urlsafe(32)
            quotation = await quotation_repo.create(
                db,
                obj_in={
                    "quote_number": quote_number,
                    "customer_id": data.customer_id,
                    "deal_id": data.deal_id,
                    "valid_until": data.valid_until,
                    "discount_amount": float(discount),
                    "status": "Draft",
                    "acceptance_token": acceptance_token,
                },
                tenant_id=tenant_id,
                created_by=created_by,
            )
            break
        except IntegrityError as e:
            if "quote_number" in str(e) or "uix_quotation_tenant_number" in str(e):
                logger.warning(f"Quotation number collision on attempt {attempt + 1}, retrying...")
                await db.rollback()
                continue
            else:
                raise

    line_items, subtotal, tax_amount = await _build_line_items(
        db, tenant_id, quotation.id, created_by, data.line_items
    )

    total_amount = subtotal - discount + tax_amount

    quotation = await quotation_repo.update(
        db,
        id=quotation.id,
        tenant_id=tenant_id,
        obj_in={
            "subtotal": float(subtotal),
            "tax_amount": float(tax_amount),
            "total_amount": float(total_amount),
        },
        updated_by=created_by,
        skip_version_check=True,
    )

    for li in line_items:
        db.add(li)

    try:
        await db.commit()
        await db.refresh(quotation)
    except Exception as exc:
        await db.rollback()
        raise exc

    logger.info(f"Quotation {quote_number} created by {created_by} in tenant {tenant_id}")

    # Fire automation trigger
    try:
        from app.services.automation_service import evaluate_trigger
        # Fetch customer email for send_email action
        customer_email = None
        try:
            from app.models.customer import Customer
            from sqlalchemy import select as _sel
            _cr = await db.execute(_sel(Customer).where(Customer.id == quotation.customer_id))
            _cust = _cr.scalar_one_or_none()
            if _cust:
                customer_email = _cust.email
        except Exception:
            pass
        await evaluate_trigger(
            db, tenant_id=tenant_id,
            trigger_event="quotation_created",
            payload={
                "entity_type": "Quotation",
                "entity_id": str(quotation.id),
                "quotation_number": quotation.quote_number,
                "total_amount": float(quotation.total_amount),
                "customer_id": str(quotation.customer_id) if quotation.customer_id else None,
                "email": customer_email or "",
                "owner_email": customer_email or "",
            },
        )
    except Exception as exc:
        logger.warning(f"[AUTOMATION] quotation_created trigger failed: {exc}")

    return quotation


async def list_quotations(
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
) -> tuple[list[Quotation], int]:
    filters = {}
    if status:
        filters["status"] = status
    else:
        # By default, exclude Archived quotations from the list
        filters["status__neq"] = "Archived"
    if customer_id:
        filters["customer_id"] = customer_id

    # Build search filter
    search_filter = None
    if search:
        search_filter = Quotation.quote_number.ilike(f"%{search}%")

    # Date range filtering
    date_filter = None
    if start_date or end_date:
        try:
            if date_field == 'valid_until':
                if start_date:
                    sd = datetime.strptime(start_date, '%Y-%m-%d').date()
                    date_filter = Quotation.valid_until >= sd
                if end_date:
                    ed = datetime.strptime(end_date, '%Y-%m-%d').date()
                    if date_filter is None:
                        date_filter = Quotation.valid_until <= ed
                    else:
                        date_filter = date_filter & (Quotation.valid_until <= ed)
            else:
                if start_date:
                    sd = datetime.strptime(start_date, '%Y-%m-%d')
                    date_filter = Quotation.created_at >= sd
                if end_date:
                    ed = datetime.strptime(end_date, '%Y-%m-%d') + timedelta(days=1)
                    if date_filter is None:
                        date_filter = Quotation.created_at < ed
                    else:
                        date_filter = date_filter & (Quotation.created_at < ed)
        except ValueError:
            logger.warning(f"Invalid date format for quotations filter: start_date={start_date}, end_date={end_date}")

    # Combine filters
    combined_filter = None
    if search_filter is not None and date_filter is not None:
        combined_filter = search_filter & date_filter
    elif search_filter is not None:
        combined_filter = search_filter
    elif date_filter is not None:
        combined_filter = date_filter

    return await quotation_repo.list(
        db,
        tenant_id=tenant_id,
        skip=skip,
        limit=limit,
        filters=filters,
        search_filter=combined_filter,
    )


async def get_quotation(
    db: AsyncSession,
    *,
    quotation_id: uuid.UUID,
    tenant_id: uuid.UUID,
) -> Quotation:
    return await quotation_repo.get_or_404(db, id=quotation_id, tenant_id=tenant_id)


async def get_quotation_line_items(
    db: AsyncSession,
    *,
    quotation_id: uuid.UUID,
    tenant_id: uuid.UUID,
) -> list[LineItem]:
    result = await db.execute(
        select(LineItem).where(
            LineItem.tenant_id == tenant_id,
            LineItem.parent_type == "Quotation",
            LineItem.parent_id == quotation_id,
            LineItem.is_deleted == False,
        )
    )
    return list(result.scalars().all())


async def update_quotation(
    db: AsyncSession,
    *,
    quotation_id: uuid.UUID,
    tenant_id: uuid.UUID,
    data: QuotationCreate,
    expected_version: int,
    updated_by: uuid.UUID,
) -> Quotation:
    """
    Update a quotation with line items.
    Only allowed for Draft and Sent status.
    """
    quotation = await get_quotation(db, quotation_id=quotation_id, tenant_id=tenant_id)

    if quotation.status in LOCKED_STATUSES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Cannot update a '{quotation.status}' quotation. Only Draft and Sent quotations can be edited."
        )

    await get_customer(db, customer_id=data.customer_id, tenant_id=tenant_id)
    if data.deal_id:
        await get_deal(db, deal_id=data.deal_id, tenant_id=tenant_id)

    discount = Decimal(str(data.discount_amount or 0))

    # Delete existing line items
    result = await db.execute(
        select(LineItem).where(
            LineItem.tenant_id == tenant_id,
            LineItem.parent_type == "Quotation",
            LineItem.parent_id == quotation_id,
        )
    )
    existing_items = list(result.scalars().all())
    for item in existing_items:
        item.is_deleted = True

    # Build new line items
    line_items, subtotal, tax_amount = await _build_line_items(
        db, tenant_id, quotation_id, updated_by, data.line_items
    )

    total_amount = subtotal - discount + tax_amount

    # Update quotation
    updated = await quotation_repo.update(
        db,
        id=quotation_id,
        tenant_id=tenant_id,
        obj_in={
            "customer_id": data.customer_id,
            "deal_id": data.deal_id,
            "valid_until": data.valid_until,
            "discount_amount": float(discount),
            "subtotal": float(subtotal),
            "tax_amount": float(tax_amount),
            "total_amount": float(total_amount),
        },
        updated_by=updated_by,
        expected_version=expected_version,
    )

    # Add new line items
    for li in line_items:
        db.add(li)

    try:
        await db.commit()
        await db.refresh(updated)
    except Exception as exc:
        await db.rollback()
        raise exc

    logger.info(f"Quotation {quotation.quote_number} updated by {updated_by}")

    return updated


async def update_quotation_status(
    db: AsyncSession,
    *,
    quotation_id: uuid.UUID,
    tenant_id: uuid.UUID,
    data: QuotationStatusUpdate,
    updated_by: uuid.UUID,
) -> Quotation:
    quotation = await get_quotation(db, quotation_id=quotation_id, tenant_id=tenant_id)
    if quotation.status in LOCKED_STATUSES and data.status == "Draft":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail=f"Cannot revert a '{quotation.status}' quotation back to Draft.")

    updated = await quotation_repo.update(
        db,
        id=quotation_id,
        tenant_id=tenant_id,
        obj_in={"status": data.status},
        updated_by=updated_by,
        expected_version=data.expected_version,
    )

    # Fire quotation_sent / quotation_accepted triggers using a fresh DB session
    # so the trigger doesn't conflict with the caller's in-progress transaction.
    import asyncio
    asyncio.create_task(
        _fire_quotation_status_trigger_fresh(str(quotation_id), str(tenant_id), data.status)
    )

    return updated


async def _fire_quotation_status_trigger_fresh(
    quotation_id: str, tenant_id: str, new_status: str
) -> None:
    """
    Fire quotation_sent or quotation_accepted trigger using a FRESH DB session.
    This avoids the asyncpg 'another operation is in progress' error that occurs
    when create_task tries to reuse the caller's still-open transaction.
    """
    trigger_map = {"Sent": "quotation_sent", "Accepted": "quotation_accepted"}
    event = trigger_map.get(new_status)
    if not event:
        return
    try:
        from app.db.session import AsyncSessionLocal
        from app.services.automation_service import evaluate_trigger
        from app.models.quotation import Quotation
        from app.models.customer import Customer
        from sqlalchemy import select
        import uuid as _uuid

        qid = _uuid.UUID(quotation_id)
        tid = _uuid.UUID(tenant_id)

        async with AsyncSessionLocal() as fresh_db:
            # Fetch quotation
            q_res = await fresh_db.execute(
                select(Quotation).where(Quotation.id == qid, Quotation.is_deleted == False)
            )
            quotation = q_res.scalar_one_or_none()
            if not quotation:
                return

            # Fetch customer email
            customer_email = None
            if quotation.customer_id:
                c_res = await fresh_db.execute(
                    select(Customer).where(Customer.id == quotation.customer_id)
                )
                cust = c_res.scalar_one_or_none()
                if cust:
                    customer_email = cust.email

            await evaluate_trigger(
                fresh_db, tenant_id=tid,
                trigger_event=event,
                payload={
                    "entity_type": "Quotation",
                    "entity_id": str(quotation.id),
                    "quotation_number": getattr(quotation, "quote_number", getattr(quotation, "quotation_number", "")),
                    "total_amount": float(quotation.total_amount),
                    "customer_id": str(quotation.customer_id) if quotation.customer_id else None,
                    "email": customer_email or "",
                    "owner_email": customer_email or "",
                    "accept_link": (
                        f"/quotations/accept/{quotation.acceptance_token}"
                        if getattr(quotation, "acceptance_token", None) else ""
                    ),
                },
            )
    except Exception as exc:
        logger.warning(f"[AUTOMATION] {event} trigger failed: {exc}")


async def _fire_quotation_status_trigger(
    db, quotation, tenant_id: uuid.UUID, new_status: str
) -> None:
    """Legacy helper — kept for compatibility but now calls the fresh-session version."""
    await _fire_quotation_status_trigger_fresh(
        str(quotation.id), str(tenant_id), new_status
    )


async def generate_pdf(
    db: AsyncSession,
    *,
    quotation_id: uuid.UUID,
    tenant_id: uuid.UUID,
    requested_by: uuid.UUID,
) -> str:
    from app.services.pdf_service import generate_pdf_from_html, build_quotation_html

    quotation = await get_quotation(db, quotation_id=quotation_id, tenant_id=tenant_id)
    line_items = await get_quotation_line_items(db, quotation_id=quotation_id, tenant_id=tenant_id)

    # Get currency symbol
    currency = getattr(quotation, 'currency', 'USD')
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

    html = build_quotation_html(
        quote_number=quotation.quote_number,
        status=quotation.status,
        valid_until=str(quotation.valid_until) if quotation.valid_until else None,
        rows=rows,
        subtotal=float(quotation.subtotal),
        discount_amount=float(quotation.discount_amount),
        tax_amount=float(quotation.tax_amount),
        total_amount=float(quotation.total_amount),
        currency=getattr(quotation, 'currency', 'USD'),
    )

    bucket = "quotations"
    object_name = f"{tenant_id}/{quotation.quote_number}.pdf"

    presigned_url = await generate_pdf_from_html(html, bucket, object_name, tenant_id)

    quotation.pdf_path = f"{bucket}/{object_name}"
    await db.commit()

    logger.info(f"PDF generated for quotation {quotation.quote_number} by {requested_by}")
    return presigned_url
