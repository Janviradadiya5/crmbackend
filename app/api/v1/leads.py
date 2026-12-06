from app.core.responses import ok, paginated, ApiResponse, ApiListResponse
from app.core.rate_limit import limiter, RateLimits
from fastapi import APIRouter, Depends, Query, status, Header, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession
import uuid

from app.db.session import get_db
from app.api.dependencies.auth import (
    get_current_user_id,
    get_current_tenant_id,
    RoleChecker,
    get_tenant_by_api_key,
)
from app.schemas.lead import (
    LeadCreate, LeadUpdate, LeadResponse, LeadListResponse
)
from app.services import lead_service

router = APIRouter(prefix="/leads", tags=["Leads Management"])

_read   = Depends(RoleChecker(["leads:read"]))
_write  = Depends(RoleChecker(["leads:write"]))
_del    = Depends(RoleChecker(["leads:delete"]))


@router.get("/")
async def list_leads(
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    status: str | None = Query(None, description="Filter by status"),
    source: str | None = Query(None, description="Filter by source"),
    owner_id: uuid.UUID | None = Query(None, description="Filter by owner"),
    search: str | None = Query(None, description="Search by name, email, or company"),
    start_date: str | None = Query(None, description="Filter by start date (YYYY-MM-DD)"),
    end_date: str | None = Query(None, description="Filter by end date (YYYY-MM-DD)"),
    date_field: str | None = Query(None, description="Which date field to filter: created_at or converted_at"),
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    _: None = _read,
):
    """List all leads within the current tenant with optional filters and search."""
    filters = {}
    if status:
        filters["status"] = status
    if source:
        filters["source"] = source
    if owner_id:
        filters["owner_id"] = owner_id
    if start_date:
        filters["start_date"] = start_date
    if end_date:
        filters["end_date"] = end_date
    if date_field:
        filters["date_field"] = date_field
    
    items, total = await lead_service.list_leads(
        db, tenant_id=tenant_id, skip=skip, limit=limit, filters=filters, search=search
    )
    return paginated([LeadResponse.model_validate(c) for c in items], total=total, skip=skip, limit=limit)


@router.post("/", response_model=ApiResponse[LeadResponse], status_code=status.HTTP_201_CREATED)
async def create_lead(
    payload: LeadCreate,
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    user_id: uuid.UUID = Depends(get_current_user_id),
    _: None = _write,
):
    """Create a new lead."""
    lead = await lead_service.create_lead(
        db, data=payload, tenant_id=tenant_id, created_by=user_id
    )
    return ok(LeadResponse.model_validate(lead).model_dump())


@router.get("/{lead_id}", response_model=ApiResponse[LeadResponse])
async def get_lead(
    lead_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    _: None = _read,
):
    """Get a lead by ID."""
    lead = await lead_service.get_lead(db, lead_id=lead_id, tenant_id=tenant_id)
    return ok(LeadResponse.model_validate(lead).model_dump())


@router.put("/{lead_id}", response_model=ApiResponse[LeadResponse])
async def update_lead(
    lead_id: uuid.UUID,
    payload: LeadUpdate,
    expected_version: int = Query(..., description="Current record version for optimistic locking"),
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    current_user_id: uuid.UUID = Depends(get_current_user_id),
    _: None = _write,
):
    """Update a lead. Requires current version for conflict safety."""
    lead = await lead_service.update_lead(
        db, lead_id=lead_id, tenant_id=tenant_id,
        data=payload, updated_by=current_user_id, expected_version=expected_version,
    )
    return ok(LeadResponse.model_validate(lead).model_dump())


@router.delete("/{lead_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_lead(
    lead_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    current_user_id: uuid.UUID = Depends(get_current_user_id),
    _: None = _del,
):
    """Soft-delete a lead."""
    await lead_service.delete_lead(
        db, lead_id=lead_id, tenant_id=tenant_id, deleted_by=current_user_id
    )


@router.post("/{lead_id}/convert", response_model=ApiResponse[dict])
async def convert_lead(
    lead_id: uuid.UUID,
    expected_version: int = Query(..., description="Current record version for optimistic locking"),
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    current_user_id: uuid.UUID = Depends(get_current_user_id),
    _: None = _write,
):
    """Convert a Lead to a Customer. Creates Customer (and Company if needed)."""
    result = await lead_service.convert_lead_to_customer(
        db,
        lead_id=lead_id,
        tenant_id=tenant_id,
        converted_by=current_user_id,
        expected_version=expected_version,
    )
    return ok(result)


@router.post("/merge", response_model=ApiResponse[dict])
async def merge_leads(
    source_lead_id: uuid.UUID = Query(..., description="ID of the lead to merge from"),
    target_lead_id: uuid.UUID = Query(..., description="ID of the lead to merge into"),
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    current_user_id: uuid.UUID = Depends(get_current_user_id),
    _: None = _write,
):
    """
    Merge two leads. Activities, tasks, and timeline entries move from source to target.
    Source lead is archived via soft delete.
    """
    result = await lead_service.merge_leads(
        db,
        source_lead_id=source_lead_id,
        target_lead_id=target_lead_id,
        tenant_id=tenant_id,
        merged_by=current_user_id,
    )
    return ok(result)


@router.options("/public/webhook")
async def options_webhook():
    """Handle OPTIONS preflight request for CORS"""
    return {"message": "OK"}

@router.post("/public/webhook", response_model=ApiResponse[LeadResponse], status_code=status.HTTP_201_CREATED)
@limiter.limit(RateLimits.WEBHOOK)
async def public_lead_webhook(
    request: Request,
    payload: LeadCreate,
    x_api_key: str = Header(None, alias="X-API-Key", description="API key for authentication"),
    db: AsyncSession = Depends(get_db),
):
    """
    Public webhook endpoint for website lead submissions.
    No authentication required - uses API key for tenant identification.
    Automatically sets source to 'Website' if not provided.
    """
    if not x_api_key:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="API key is required in X-API-Key header."
        )
    
    # Validate API key and get tenant ID
    tenant_id = await get_tenant_by_api_key(x_api_key, db)
    
    # Set source to Website if not provided
    if not payload.source:
        from app.schemas.lead import LEAD_SOURCES
        payload.source = "Website"
    
    # Create lead with system user as creator
    lead = await lead_service.create_lead(
        db, data=payload, tenant_id=tenant_id, created_by=None
    )
    return ok(LeadResponse.model_validate(lead).model_dump(), "Lead created successfully via webhook")
