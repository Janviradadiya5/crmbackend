from app.core.responses import ok, paginated, ApiResponse, ApiListResponse
from fastapi import APIRouter, Depends, Query, status, HTTPException
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
import uuid

from app.db.session import get_db
from app.api.dependencies.auth import get_current_user_id, get_current_tenant_id, RoleChecker
from app.schemas.quotation import (
    QuotationCreate, QuotationStatusUpdate,
    QuotationResponse, QuotationListResponse, LineItemResponse,
    QUOTATION_STATUSES,
)
from app.services import quotation_service
from app.services.tenant_settings_service import get_or_create_settings
from app.models.quotation import Quotation

router = APIRouter(prefix="/quotations", tags=["Quotations"])

_read  = Depends(RoleChecker(["quotations:read"]))
_write = Depends(RoleChecker(["quotations:write"]))


@router.get("/")
async def list_quotations(
    status: QUOTATION_STATUSES | None = Query(None, description="Filter by status"),
    customer_id: uuid.UUID | None = Query(None),
    search: str | None = Query(None, description="Search by quote number"),
    start_date: str | None = Query(None, description="Filter from date (YYYY-MM-DD)"),
    end_date: str | None = Query(None, description="Filter to date (YYYY-MM-DD)"),
    date_field: str | None = Query(None, description="Which date field to filter: created_at or valid_until"),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    _: None = _read,
):
    """List all quotations, optionally filtered by status, customer, or search by quote number."""
    items, total = await quotation_service.list_quotations(
        db, tenant_id=tenant_id, skip=skip, limit=limit,
        status=status, customer_id=customer_id, search=search,
        start_date=start_date, end_date=end_date, date_field=date_field,
    )
    return paginated([QuotationResponse.model_validate(q) for q in items], total=total, skip=skip, limit=limit)


@router.post("/", response_model=ApiResponse[QuotationResponse], status_code=status.HTTP_201_CREATED)
async def create_quotation(
    payload: QuotationCreate,
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    user_id: uuid.UUID = Depends(get_current_user_id),
    _: None = _write,
):
    """
    Create a quotation with line items in a single atomic operation.
    Totals (subtotal, tax, grand total) are auto-calculated.
    """
    quotation = await quotation_service.create_quotation(
        db, data=payload, tenant_id=tenant_id, created_by=user_id
    )
    # Fetch line items and attach
    line_items = await quotation_service.get_quotation_line_items(
        db, quotation_id=quotation.id, tenant_id=tenant_id
    )
    resp = QuotationResponse.model_validate(quotation)
    resp.line_items = [LineItemResponse.model_validate(li) for li in line_items]
    return ok(resp)


@router.get("/{quotation_id}", response_model=ApiResponse[QuotationResponse])
async def get_quotation(
    quotation_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    _: None = _read,
):
    """Get a quotation with all its line items."""
    quotation = await quotation_service.get_quotation(
        db, quotation_id=quotation_id, tenant_id=tenant_id
    )
    line_items = await quotation_service.get_quotation_line_items(
        db, quotation_id=quotation_id, tenant_id=tenant_id
    )
    resp = QuotationResponse.model_validate(quotation)
    resp.line_items = [LineItemResponse.model_validate(li) for li in line_items]
    return ok(resp.model_dump())


@router.put("/{quotation_id}/status", response_model=ApiResponse[QuotationResponse])
async def update_quotation_status(
    quotation_id: uuid.UUID,
    payload: QuotationStatusUpdate,
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    current_user_id: uuid.UUID = Depends(get_current_user_id),
    _: None = _write,
):
    """
    Update only the status of a quotation.
    Financial data (line items, totals) is immutable after creation.
    """
    quotation = await quotation_service.update_quotation_status(
        db, quotation_id=quotation_id, tenant_id=tenant_id,
        data=payload, updated_by=current_user_id,
    )
    return ok(QuotationResponse.model_validate(quotation).model_dump())


@router.put("/{quotation_id}", response_model=ApiResponse[QuotationResponse])
async def update_quotation(
    quotation_id: uuid.UUID,
    payload: QuotationCreate,
    expected_version: int = Query(..., description="Expected version for optimistic locking"),
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    current_user_id: uuid.UUID = Depends(get_current_user_id),
    _: None = _write,
):
    """
    Update a quotation with line items.
    Requires expected_version for optimistic locking.
    """
    quotation = await quotation_service.update_quotation(
        db, quotation_id=quotation_id, tenant_id=tenant_id,
        data=payload, expected_version=expected_version, updated_by=current_user_id
    )
    line_items = await quotation_service.get_quotation_line_items(
        db, quotation_id=quotation_id, tenant_id=tenant_id
    )
    resp = QuotationResponse.model_validate(quotation)
    resp.line_items = [LineItemResponse.model_validate(li) for li in line_items]
    return ok(resp.model_dump())


@router.post("/{quotation_id}/generate-pdf", response_model=ApiResponse[dict])
async def generate_pdf(
    quotation_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    current_user_id: uuid.UUID = Depends(get_current_user_id),
    _: None = _write,
):
    """
    Generate a PDF for this quotation via Gotenberg, store in MinIO,
    and return a temporary presigned download URL (valid 1 hour).
    """
    presigned_url = await quotation_service.generate_pdf(
        db, quotation_id=quotation_id, tenant_id=tenant_id, requested_by=current_user_id
    )
    return ok({"pdf_url": presigned_url})


@router.get("/accept/{token}", response_model=ApiResponse[dict])
async def get_public_quotation(
    token: str,
    db: AsyncSession = Depends(get_db),
):
    """
    Public endpoint — fetch quotation details by acceptance token, without authentication.
    Used by the customer-facing acceptance page to display the quotation.
    Does NOT change the quotation status.
    """
    result = await db.execute(
        select(Quotation).where(
            Quotation.acceptance_token == token,
            Quotation.is_deleted == False
        )
    )
    quotation = result.scalar_one_or_none()

    if not quotation:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Invalid or expired acceptance link."
        )

    # Get tenant settings for currency
    settings = await get_or_create_settings(db, tenant_id=quotation.tenant_id, user_id=quotation.created_by)

    line_items = await quotation_service.get_quotation_line_items(
        db, quotation_id=quotation.id, tenant_id=quotation.tenant_id
    )
    resp = QuotationResponse.model_validate(quotation)
    resp.line_items = [LineItemResponse.model_validate(li) for li in line_items]
    resp.currency = settings.currency
    return ok(resp.model_dump())


class PublicQuotationDecision(BaseModel):
    decision: str  # "accept" | "decline"


@router.post("/accept/{token}", response_model=ApiResponse[dict])
async def respond_to_public_quotation(
    token: str,
    payload: PublicQuotationDecision,
    db: AsyncSession = Depends(get_db),
):
    """
    Public endpoint — accept or decline a quotation by acceptance token.
    Body: { "decision": "accept" | "decline" }
    Does NOT require authentication — uses the secure one-time token.
    """
    if payload.decision not in ("accept", "decline"):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail='decision must be "accept" or "decline"'
        )

    result = await db.execute(
        select(Quotation).where(
            Quotation.acceptance_token == token,
            Quotation.is_deleted == False
        )
    )
    quotation = result.scalar_one_or_none()

    if not quotation:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Invalid or expired acceptance link."
        )

    if quotation.status in ("Accepted", "Rejected", "Expired"):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"This quotation has already been {quotation.status.lower()} and cannot be changed."
        )

    new_status = "Accepted" if payload.decision == "accept" else "Rejected"

    from app.schemas.quotation import QuotationStatusUpdate
    updated = await quotation_service.update_quotation_status(
        db,
        quotation_id=quotation.id,
        tenant_id=quotation.tenant_id,
        data=QuotationStatusUpdate(status=new_status, expected_version=quotation.version),
        updated_by=None,
    )

    return ok({
        "message": f"Quotation {new_status.lower()} successfully.",
        "quotation_number": updated.quotation_number,
        "status": updated.status,
    })
