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
from app.schemas.contact import (
    ContactCreate, ContactUpdate, ContactResponse, ContactListResponse
)
from app.services import contact_service

router = APIRouter(prefix="/contacts", tags=["Contacts Management"])

_read   = Depends(RoleChecker(["contacts:read"]))
_write  = Depends(RoleChecker(["contacts:write"]))
_del    = Depends(RoleChecker(["contacts:delete"]))


@router.get("/")
async def list_contacts(
    company_id: uuid.UUID | None = Query(None, description="Filter by company"),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    _: None = _read,
):
    """List all contacts within the current tenant, optionally filtered by company."""
    items, total = await contact_service.list_contacts(
        db, tenant_id=tenant_id, skip=skip, limit=limit, company_id=company_id
    )
    return paginated([ContactResponse.model_validate(c) for c in items], total=total, skip=skip, limit=limit)


@router.post("/", response_model=ApiResponse[ContactResponse], status_code=status.HTTP_201_CREATED)
async def create_contact(
    payload: ContactCreate,
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    user_id: uuid.UUID = Depends(get_current_user_id),
    _: None = _write,
):
    """Create a new contact."""
    contact = await contact_service.create_contact(
        db, data=payload, tenant_id=tenant_id, created_by=user_id
    )
    return ok(ContactResponse.model_validate(contact).model_dump())


@router.get("/{contact_id}", response_model=ApiResponse[ContactResponse])
async def get_contact(
    contact_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    _: None = _read,
):
    """Get a contact by ID."""
    contact = await contact_service.get_contact(db, contact_id=contact_id, tenant_id=tenant_id)
    return ok(ContactResponse.model_validate(contact).model_dump())


@router.put("/{contact_id}", response_model=ApiResponse[ContactResponse])
async def update_contact(
    contact_id: uuid.UUID,
    payload: ContactUpdate,
    expected_version: int = Query(..., description="Current record version for optimistic locking"),
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    current_user_id: uuid.UUID = Depends(get_current_user_id),
    _: None = _write,
):
    """Update a contact. Requires current version for conflict safety."""
    contact = await contact_service.update_contact(
        db, contact_id=contact_id, tenant_id=tenant_id,
        data=payload, updated_by=current_user_id, expected_version=expected_version,
    )
    return ok(ContactResponse.model_validate(contact).model_dump())


@router.delete("/{contact_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_contact(
    contact_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    current_user_id: uuid.UUID = Depends(get_current_user_id),
    _: None = _del,
):
    """Soft-delete a contact."""
    await contact_service.delete_contact(
        db, contact_id=contact_id, tenant_id=tenant_id, deleted_by=current_user_id
    )
