from app.core.responses import ok, paginated, ApiResponse, ApiListResponse
from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession
import uuid

from app.db.session import get_db
from app.api.dependencies.auth import (
    get_current_user_id,
    get_current_tenant_id,
    RoleChecker,
)
from app.schemas.customer import (
    CustomerCreate, CustomerUpdate, CustomerResponse, CustomerListResponse
)
from app.services import customer_service

router = APIRouter(prefix="/customers", tags=["Customers Management"])

_read   = Depends(RoleChecker(["customers:read"]))
_write  = Depends(RoleChecker(["customers:write"]))
_del    = Depends(RoleChecker(["customers:delete"]))


@router.get("/")
async def list_customers(
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    status: str | None = Query(None, description="Filter by status"),
    company_id: uuid.UUID | None = Query(None, description="Filter by company"),
    owner_id: uuid.UUID | None = Query(None, description="Filter by owner"),
    tag: str | None = Query(None, description="Filter by tag name"),
    tag_ids: str | None = Query(None, description="Filter by tag IDs (comma-separated)"),
    search: str | None = Query(None, description="Search by name or email"),
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    _: None = _read,
):
    """List all customers within the current tenant with optional filters and search."""
    filters = {}
    if status:
        filters["status"] = status
    if company_id:
        filters["company_id"] = company_id
    if owner_id:
        filters["owner_id"] = owner_id
    
    items, total = await customer_service.list_customers(
        db, tenant_id=tenant_id, skip=skip, limit=limit, filters=filters, search=search, tag=tag, tag_ids=tag_ids
    )
    return paginated([CustomerResponse.model_validate(c) for c in items], total=total, skip=skip, limit=limit)


@router.post("/", response_model=ApiResponse[CustomerResponse], status_code=status.HTTP_201_CREATED)
async def create_customer(
    payload: CustomerCreate,
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    user_id: uuid.UUID = Depends(get_current_user_id),
    _: None = _write,
):
    """Create a new customer."""
    customer = await customer_service.create_customer(
        db, data=payload, tenant_id=tenant_id, created_by=user_id
    )
    return ok(CustomerResponse.model_validate(customer).model_dump())


@router.get("/{customer_id}", response_model=ApiResponse[CustomerResponse])
async def get_customer(
    customer_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    _: None = _read,
):
    """Get a customer by ID."""
    customer = await customer_service.get_customer(db, customer_id=customer_id, tenant_id=tenant_id)
    return ok(CustomerResponse.model_validate(customer).model_dump())


@router.put("/{customer_id}", response_model=ApiResponse[CustomerResponse])
async def update_customer(
    customer_id: uuid.UUID,
    payload: CustomerUpdate,
    expected_version: int = Query(..., description="Current record version for optimistic locking"),
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    current_user_id: uuid.UUID = Depends(get_current_user_id),
    _: None = _write,
):
    """Update a customer. Requires current version for conflict safety."""
    customer = await customer_service.update_customer(
        db, customer_id=customer_id, tenant_id=tenant_id,
        data=payload, updated_by=current_user_id, expected_version=expected_version,
    )
    return ok(CustomerResponse.model_validate(customer).model_dump())


@router.delete("/{customer_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_customer(
    customer_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    current_user_id: uuid.UUID = Depends(get_current_user_id),
    _: None = _del,
):
    """Soft-delete a customer."""
    await customer_service.delete_customer(
        db, customer_id=customer_id, tenant_id=tenant_id, deleted_by=current_user_id
    )
