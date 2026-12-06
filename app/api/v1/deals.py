from app.core.responses import ok, paginated, ApiResponse, ApiListResponse
from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession
import uuid

from app.db.session import get_db
from app.api.dependencies.auth import (
    get_current_user_id,
    get_current_tenant_id,
    RoleChecker,
    get_current_user,
)
from app.schemas.deal import (
    DealCreate, DealUpdate, DealResponse, DealListResponse, DEAL_STAGES
)
from app.services import deal_service

router = APIRouter(prefix="/deals", tags=["Deals Management"])

_read   = Depends(RoleChecker(["deals:read"]))
_write  = Depends(RoleChecker(["deals:write"]))
_del    = Depends(RoleChecker(["deals:delete"]))


@router.get("/")
async def list_deals(
    stage: DEAL_STAGES | None = Query(None, description="Filter deals by stage (for Kanban columns)"),
    owner_id: uuid.UUID | None = Query(None, description="Filter by owner"),
    customer_id: uuid.UUID | None = Query(None, description="Filter by customer"),
    company_id: uuid.UUID | None = Query(None, description="Filter by company"),
    search: str | None = Query(None, description="Search by deal name"),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    _: None = _read,
):
    """List all deals within the current tenant, optionally filtered by stage and other criteria."""
    filters = {}
    if stage:
        filters["stage"] = stage
    if owner_id:
        filters["owner_id"] = owner_id
    if customer_id:
        filters["customer_id"] = customer_id
    if company_id:
        filters["company_id"] = company_id
    
    items, total = await deal_service.list_deals(
        db, tenant_id=tenant_id, skip=skip, limit=limit, filters=filters, search=search
    )
    return paginated([DealResponse.model_validate(d) for d in items], total=total, skip=skip, limit=limit)


@router.post("/", response_model=ApiResponse[DealResponse], status_code=status.HTTP_201_CREATED)
async def create_deal(
    payload: DealCreate,
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    user_id: uuid.UUID = Depends(get_current_user_id),
    _: None = _write,
):
    """Create a new deal."""
    deal = await deal_service.create_deal(
        db, data=payload, tenant_id=tenant_id, created_by=user_id
    )
    return ok(DealResponse.model_validate(deal).model_dump())


@router.get("/{deal_id}")
async def get_deal(
    deal_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    _: None = _read,
):
    """Get a deal by ID."""
    deal = await deal_service.get_deal(db, deal_id=deal_id, tenant_id=tenant_id)
    return ok(DealResponse.model_validate(deal).model_dump())


@router.put("/{deal_id}", response_model=ApiResponse[DealResponse])
async def update_deal(
    deal_id: uuid.UUID,
    payload: DealUpdate,
    expected_version: int = Query(..., description="Current record version for optimistic locking"),
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    current_user_id: uuid.UUID = Depends(get_current_user_id),
    _: None = _write,
):
    """Update a deal (Kanban Drag & Drop). Requires current version for conflict safety."""
    deal = await deal_service.update_deal(
        db, deal_id=deal_id, tenant_id=tenant_id,
        data=payload, updated_by=current_user_id, expected_version=expected_version,
    )
    return ok(DealResponse.model_validate(deal).model_dump())


@router.delete("/{deal_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_deal(
    deal_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    current_user_id: uuid.UUID = Depends(get_current_user_id),
    _: None = _del,
):
    """Soft-delete a deal."""
    await deal_service.delete_deal(
        db, deal_id=deal_id, tenant_id=tenant_id, deleted_by=current_user_id
    )


@router.post("/{deal_id}/reopen", response_model=ApiResponse[DealResponse])
async def reopen_deal(
    deal_id: uuid.UUID,
    expected_version: int = Query(..., description="Current record version for optimistic locking"),
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    current_user_id: uuid.UUID = Depends(get_current_user_id),
    _: None = _write,
):
    """Reopen a lost deal by moving it back to the pipeline."""
    deal = await deal_service.reopen_deal(
        db, deal_id=deal_id, tenant_id=tenant_id,
        reopened_by=current_user_id, expected_version=expected_version,
    )
    return ok(DealResponse.model_validate(deal).model_dump())
