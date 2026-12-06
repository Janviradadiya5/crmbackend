from app.core.responses import ok, paginated, ApiResponse, ApiListResponse
from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession
import uuid

from app.db.session import get_db
from app.api.dependencies.auth import (
    get_current_user_id, get_current_tenant_id, RoleChecker, get_current_user,
)
from app.schemas.invoice import (
    InvoiceCreate, InvoiceUpdate, InvoiceStatusUpdate, InvoiceResponse, InvoiceListResponse,
    PaymentCreate, PaymentResponse, INVOICE_STATUSES
)
from app.schemas.quotation import LineItemResponse
from app.services import invoice_service

router = APIRouter(prefix="/invoices", tags=["Invoices & Payments"])

_read  = Depends(RoleChecker(["invoices:read"]))
_write = Depends(RoleChecker(["invoices:write"]))


@router.get("/")
async def list_invoices(
    status: INVOICE_STATUSES | None = Query(None, description="Filter by status"),
    customer_id: uuid.UUID | None = Query(None),
    search: str | None = Query(None, description="Search by invoice number"),
    start_date: str | None = Query(None, description="Filter from date (YYYY-MM-DD)"),
    end_date: str | None = Query(None, description="Filter to date (YYYY-MM-DD)"),
    date_field: str | None = Query(None, description="Which date field to filter: created_at or due_date"),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    _: None = _read,
):
    """List all invoices with optional filters and search."""
    items, total = await invoice_service.list_invoices(
        db, tenant_id=tenant_id, skip=skip, limit=limit,
        status=status, customer_id=customer_id, search=search,
        start_date=start_date, end_date=end_date, date_field=date_field,
    )
    return paginated([InvoiceResponse.model_validate(inv) for inv in items], total=total, skip=skip, limit=limit)


@router.post("/", response_model=ApiResponse[InvoiceResponse], status_code=status.HTTP_201_CREATED)
async def create_invoice(
    payload: InvoiceCreate,
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    user_id: uuid.UUID = Depends(get_current_user_id),
    _: None = _write,
):
    """
    Create an invoice with line items in a single atomic operation.
    If quotation_id is provided and line_items is empty, it clones the quotation's line items.
    """
    invoice = await invoice_service.create_invoice(
        db, data=payload, tenant_id=tenant_id, created_by=user_id
    )
    line_items = await invoice_service.get_invoice_line_items(
        db, invoice_id=invoice.id, tenant_id=tenant_id
    )
    payments = await invoice_service.get_invoice_payments(
        db, invoice_id=invoice.id, tenant_id=tenant_id
    )
    
    resp = InvoiceResponse.model_validate(invoice)
    resp.line_items = [LineItemResponse.model_validate(li) for li in line_items]
    resp.payments = [PaymentResponse.model_validate(p) for p in payments]
    return ok(resp)


@router.get("/{invoice_id}")
async def get_invoice(
    invoice_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    _: None = _read,
):
    """Get an invoice with all its line items and payments."""
    invoice = await invoice_service.get_invoice(
        db, invoice_id=invoice_id, tenant_id=tenant_id
    )
    line_items = await invoice_service.get_invoice_line_items(
        db, invoice_id=invoice_id, tenant_id=tenant_id
    )
    payments = await invoice_service.get_invoice_payments(
        db, invoice_id=invoice_id, tenant_id=tenant_id
    )

    resp = InvoiceResponse.model_validate(invoice)
    resp.line_items = [LineItemResponse.model_validate(li) for li in line_items]
    resp.payments = [PaymentResponse.model_validate(p) for p in payments]
    return ok(resp)


@router.put("/{invoice_id}", response_model=ApiResponse[InvoiceResponse])
async def update_invoice(
    invoice_id: uuid.UUID,
    payload: InvoiceUpdate,
    expected_version: int = Query(..., description="Current record version for optimistic locking"),
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    current_user_id: uuid.UUID = Depends(get_current_user_id),
    _: None = _write,
):
    """Update an invoice. Requires current version for conflict safety."""
    invoice = await invoice_service.update_invoice(
        db, invoice_id=invoice_id, tenant_id=tenant_id,
        data=payload, updated_by=current_user_id, expected_version=expected_version,
    )
    line_items = await invoice_service.get_invoice_line_items(
        db, invoice_id=invoice.id, tenant_id=tenant_id
    )
    payments = await invoice_service.get_invoice_payments(
        db, invoice_id=invoice.id, tenant_id=tenant_id
    )
    
    resp = InvoiceResponse.model_validate(invoice)
    resp.line_items = [LineItemResponse.model_validate(li) for li in line_items]
    resp.payments = [PaymentResponse.model_validate(p) for p in payments]
    return ok(resp)


@router.put("/{invoice_id}/status", response_model=ApiResponse[InvoiceResponse])
async def update_invoice_status(
    invoice_id: uuid.UUID,
    payload: InvoiceStatusUpdate,
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    current_user_id: uuid.UUID = Depends(get_current_user_id),
    _: None = _write,
):
    """Update only the status of an invoice."""
    invoice = await invoice_service.update_invoice_status(
        db, invoice_id=invoice_id, tenant_id=tenant_id,
        data=payload, updated_by=current_user_id,
    )
    return ok(InvoiceResponse.model_validate(invoice).model_dump())


@router.post("/{invoice_id}/payments", response_model=ApiResponse[PaymentResponse], status_code=status.HTTP_201_CREATED)
async def record_payment(
    invoice_id: uuid.UUID,
    payload: PaymentCreate,
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    current_user_id: uuid.UUID = Depends(get_current_user_id),
    _: None = _write,
):
    """Record a payment against an invoice and automatically update its status and amount_paid."""
    payment, _ = await invoice_service.record_payment(
        db, invoice_id=invoice_id, tenant_id=tenant_id,
        data=payload, created_by=current_user_id,
    )
    return ok(PaymentResponse.model_validate(payment).model_dump())


@router.get("/{invoice_id}/payments", response_model=ApiResponse[list[PaymentResponse]])
async def list_payments(
    invoice_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    _: None = _read,
):
    """List all payments recorded against an invoice."""
    payments = await invoice_service.get_invoice_payments(
        db, invoice_id=invoice_id, tenant_id=tenant_id
    )
    return ok([PaymentResponse.model_validate(p).model_dump() for p in payments])


@router.post("/{invoice_id}/generate-pdf", response_model=ApiResponse[dict])
async def generate_pdf(
    invoice_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    current_user_id: uuid.UUID = Depends(get_current_user_id),
    _: None = _write,
):
    """Generate a PDF for this invoice via Gotenberg and return a MinIO presigned URL."""
    presigned_url = await invoice_service.generate_pdf(
        db, invoice_id=invoice_id, tenant_id=tenant_id, requested_by=current_user_id
    )
    return ok({"pdf_url": presigned_url})
