"""
CompanyService — Business logic for Company management.
Composes GenericRepository.
"""
import uuid
import logging
from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.repository import GenericRepository
from app.models.company import Company
from app.schemas.company import CompanyCreate, CompanyUpdate

logger = logging.getLogger(__name__)
company_repo = GenericRepository(Company)

async def create_company(
    db: AsyncSession,
    *,
    data: CompanyCreate,
    tenant_id: uuid.UUID,
    created_by: uuid.UUID,
) -> Company:
    # Default owner to creator if not specified
    if not data.owner_id:
        data.owner_id = created_by

    # Optional: duplicate check. For companies, exact name in same tenant
    duplicate = await company_repo.exists(
        db, tenant_id=tenant_id, filters={"name": data.name}
    )
    if duplicate:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"A company named '{data.name}' already exists.",
        )

    # Convert complex schema (AddressSchema) to dict for DB JSONB column if needed
    obj_in = data.model_dump(exclude_unset=True)

    company = await company_repo.create(
        db, obj_in=obj_in, tenant_id=tenant_id, created_by=created_by
    )
    logger.info(f"Company created: {company.id} by {created_by} in tenant {tenant_id}")
    return company

async def list_companies(
    db: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    skip: int = 0,
    limit: int = 50,
    filters: dict | None = None,
    search: str | None = None,
) -> tuple[list[Company], int]:
    """
    List companies with optional filters and search.
    Filters: industry, owner_id
    Search: searches across name, email
    """
    from sqlalchemy import or_
    
    # Build search filter if provided
    search_filter = None
    if search:
        search_filter = or_(
            Company.name.ilike(f"%{search}%"),
            Company.email.ilike(f"%{search}%"),
        )
    
    return await company_repo.list(
        db, 
        tenant_id=tenant_id, 
        skip=skip, 
        limit=limit, 
        filters=filters or {},
        search_filter=search_filter
    )

async def get_company(
    db: AsyncSession,
    *,
    company_id: uuid.UUID,
    tenant_id: uuid.UUID,
) -> Company:
    return await company_repo.get_or_404(db, id=company_id, tenant_id=tenant_id)

async def update_company(
    db: AsyncSession,
    *,
    company_id: uuid.UUID,
    tenant_id: uuid.UUID,
    data: CompanyUpdate,
    updated_by: uuid.UUID,
    expected_version: int,
) -> Company:
    obj_in = data.model_dump(exclude_unset=True)
    return await company_repo.update(
        db,
        id=company_id,
        tenant_id=tenant_id,
        obj_in=obj_in,
        updated_by=updated_by,
        expected_version=expected_version,
    )

async def delete_company(
    db: AsyncSession,
    *,
    company_id: uuid.UUID,
    tenant_id: uuid.UUID,
    deleted_by: uuid.UUID,
) -> bool:
    return await company_repo.soft_delete(
        db, id=company_id, tenant_id=tenant_id, deleted_by=deleted_by
    )
