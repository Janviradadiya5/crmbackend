import uuid
import logging
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from fastapi import HTTPException, status

from app.db.repository import GenericRepository
from app.models.contact import Contact
from app.models.company import Company
from app.schemas.contact import ContactCreate, ContactUpdate

logger = logging.getLogger(__name__)
contact_repo = GenericRepository(Contact)


async def list_contacts(
    db: AsyncSession,
    tenant_id: uuid.UUID,
    skip: int = 0,
    limit: int = 50,
    company_id: uuid.UUID | None = None,
) -> tuple[list[Contact], int]:
    """List contacts for a tenant, optionally filtered by company."""
    filters = {}
    if company_id:
        filters["company_id"] = company_id
    
    items, total = await contact_repo.list(
        db,
        tenant_id=tenant_id,
        skip=skip,
        limit=limit,
        filters=filters,
    )
    return items, total


async def get_contact(
    db: AsyncSession,
    contact_id: uuid.UUID,
    tenant_id: uuid.UUID,
) -> Contact:
    """Get a contact by ID."""
    contact = await contact_repo.get(db, id=contact_id, tenant_id=tenant_id)
    if not contact:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Contact not found"
        )
    return contact


async def create_contact(
    db: AsyncSession,
    *,
    data: ContactCreate,
    tenant_id: uuid.UUID,
    created_by: uuid.UUID,
) -> Contact:
    """Create a new contact. If is_primary=True, ensure only one primary contact per company."""
    # Validate company exists only if company_id is provided
    if data.company_id:
        company_result = await db.execute(
            select(Company).where(
                Company.id == data.company_id,
                Company.tenant_id == tenant_id,
                Company.is_deleted == False
            )
        )
        company = company_result.scalar_one_or_none()
        if not company:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Company not found"
            )
    
    # If setting as primary, remove primary status from existing primary contact
    if data.is_primary and data.company_id:
        existing_primary_result = await db.execute(
            select(Contact).where(
                Contact.company_id == data.company_id,
                Contact.is_primary == True,
                Contact.is_deleted == False
            )
        )
        existing_primary = existing_primary_result.scalar_one_or_none()
        if existing_primary:
            existing_primary.is_primary = False
            await db.flush()
    
    contact = await contact_repo.create(
        db,
        obj_in={
            "first_name": data.first_name,
            "last_name": data.last_name,
            "email": data.email,
            "phone": data.phone,
            "job_title": data.job_title,
            "company_id": data.company_id,
            "is_primary": data.is_primary,
        },
        tenant_id=tenant_id,
        created_by=created_by,
    )
    
    # Update company's primary_contact_id if this is primary
    if data.is_primary and data.company_id:
        company.primary_contact_id = contact.id
        await db.flush()
    
    return contact


async def update_contact(
    db: AsyncSession,
    *,
    contact_id: uuid.UUID,
    tenant_id: uuid.UUID,
    data: ContactUpdate,
    updated_by: uuid.UUID,
    expected_version: int,
) -> Contact:
    """Update a contact. Handle primary contact logic."""
    contact = await get_contact(db, contact_id=contact_id, tenant_id=tenant_id)
    
    # If changing primary status
    if data.is_primary is not None and data.is_primary != contact.is_primary:
        if data.is_primary:
            # Remove primary from existing primary contact
            existing_primary_result = await db.execute(
                select(Contact).where(
                    Contact.company_id == contact.company_id,
                    Contact.is_primary == True,
                    Contact.id != contact_id,
                    Contact.is_deleted == False
                )
            )
            existing_primary = existing_primary_result.scalar_one_or_none()
            if existing_primary:
                existing_primary.is_primary = False
                await db.flush()
            
            # Update company's primary_contact_id
            company_result = await db.execute(
                select(Company).where(Company.id == contact.company_id)
            )
            company = company_result.scalar_one_or_none()
            if company:
                company.primary_contact_id = contact.id
                await db.flush()
        else:
            # Removing primary status, clear company's primary_contact_id
            company_result = await db.execute(
                select(Company).where(
                    Company.id == contact.company_id,
                    Company.primary_contact_id == contact_id
                )
            )
            company = company_result.scalar_one_or_none()
            if company:
                company.primary_contact_id = None
                await db.flush()
    
    contact = await contact_repo.update(
        db,
        id=contact_id,
        tenant_id=tenant_id,
        obj_in={
            "first_name": data.first_name,
            "last_name": data.last_name,
            "email": data.email,
            "phone": data.phone,
            "job_title": data.job_title,
            "is_primary": data.is_primary,
        },
        updated_by=updated_by,
        expected_version=expected_version,
    )
    
    return contact


async def delete_contact(
    db: AsyncSession,
    *,
    contact_id: uuid.UUID,
    tenant_id: uuid.UUID,
    deleted_by: uuid.UUID,
) -> None:
    """Soft-delete a contact. If primary, clear company's primary_contact_id."""
    contact = await get_contact(db, contact_id=contact_id, tenant_id=tenant_id)
    
    # If this was the primary contact, clear company's reference
    if contact.is_primary:
        company_result = await db.execute(
            select(Company).where(
                Company.id == contact.company_id,
                Company.primary_contact_id == contact_id
            )
        )
        company = company_result.scalar_one_or_none()
        if company:
            company.primary_contact_id = None
            await db.flush()
    
    await contact_repo.soft_delete(
        db,
        id=contact_id,
        tenant_id=tenant_id,
        deleted_by=deleted_by,
    )
