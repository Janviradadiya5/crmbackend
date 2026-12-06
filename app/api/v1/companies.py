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
from app.schemas.company import (
    CompanyCreate, CompanyUpdate, CompanyResponse, CompanyListResponse
)
from app.services import company_service

router = APIRouter(prefix="/companies", tags=["Companies Management"])

_read   = Depends(RoleChecker(["companies:read"]))
_write  = Depends(RoleChecker(["companies:write"]))
_del    = Depends(RoleChecker(["companies:delete"]))


@router.get("/")
async def list_companies(
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    industry: str | None = Query(None, description="Filter by industry"),
    owner_id: uuid.UUID | None = Query(None, description="Filter by owner"),
    search: str | None = Query(None, description="Search by name or email"),
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    _: None = _read,
):
    """List all companies within the current tenant with optional filters and search."""
    filters = {}
    if industry:
        filters["industry"] = industry
    if owner_id:
        filters["owner_id"] = owner_id
    
    items, total = await company_service.list_companies(
        db, tenant_id=tenant_id, skip=skip, limit=limit, filters=filters, search=search
    )
    return paginated([CompanyResponse.model_validate(c) for c in items], total=total, skip=skip, limit=limit)


@router.post("/", response_model=ApiResponse[CompanyResponse], status_code=status.HTTP_201_CREATED)
async def create_company(
    payload: CompanyCreate,
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    user_id: uuid.UUID = Depends(get_current_user_id),
    _: None = _write,
):
    """Create a new company."""
    company = await company_service.create_company(
        db, data=payload, tenant_id=tenant_id, created_by=user_id
    )
    return ok(CompanyResponse.model_validate(company).model_dump())


@router.get("/{company_id}", response_model=ApiResponse[CompanyResponse])
async def get_company(
    company_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    _: None = _read,
):
    """Get a company by ID."""
    company = await company_service.get_company(db, company_id=company_id, tenant_id=tenant_id)
    return ok(CompanyResponse.model_validate(company).model_dump())


@router.put("/{company_id}", response_model=ApiResponse[CompanyResponse])
async def update_company(
    company_id: uuid.UUID,
    payload: CompanyUpdate,
    expected_version: int = Query(..., description="Current record version for optimistic locking"),
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    current_user_id: uuid.UUID = Depends(get_current_user_id),
    _: None = _write,
):
    """Update a company. Requires current version for conflict safety."""
    company = await company_service.update_company(
        db, company_id=company_id, tenant_id=tenant_id,
        data=payload, updated_by=current_user_id, expected_version=expected_version,
    )
    return ok(CompanyResponse.model_validate(company).model_dump())


@router.delete("/{company_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_company(
    company_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    current_user_id: uuid.UUID = Depends(get_current_user_id),
    _: None = _del,
):
    """Soft-delete a company."""
    await company_service.delete_company(
        db, company_id=company_id, tenant_id=tenant_id, deleted_by=current_user_id
    )
