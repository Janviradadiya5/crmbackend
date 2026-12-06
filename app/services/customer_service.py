"""
CustomerService — Business logic for Customer management.
Composes GenericRepository.
"""
import uuid
import logging
from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.db.repository import GenericRepository
from app.models.customer import Customer
from app.schemas.customer import CustomerCreate, CustomerUpdate
from app.services.company_service import get_company
from app.services.user_service import get_user

logger = logging.getLogger(__name__)
customer_repo = GenericRepository(Customer)


async def _validate_foreign_keys(
    db: AsyncSession,
    tenant_id: uuid.UUID,
    company_id: uuid.UUID | None = None,
    owner_id: uuid.UUID | None = None
) -> None:
    """Ensure related entities exist and belong to the same tenant."""
    if company_id:
        await get_company(db, company_id=company_id, tenant_id=tenant_id)
    if owner_id:
        await get_user(db, user_id=owner_id, tenant_id=tenant_id)


async def _attach_tags(db: AsyncSession, customers: list[Customer]) -> list[Customer]:
    """
    Join CustomerTag → Tag for each customer and attach the result as a
    transient `tags` attribute (list of Tag ORM objects).

    Uses a single batch query rather than N+1 selects — fetches all
    (customer_id, Tag) pairs for the given customer IDs in one round-trip.
    """
    from app.models.tag import Tag, CustomerTag

    if not customers:
        return customers

    customer_ids = [c.id for c in customers]

    result = await db.execute(
        select(CustomerTag.customer_id, Tag)
        .join(Tag, Tag.id == CustomerTag.tag_id)
        .where(
            CustomerTag.customer_id.in_(customer_ids),
            CustomerTag.is_deleted == False,
            Tag.is_deleted == False,
        )
    )
    rows = result.all()

    # Build mapping: customer_id → [Tag, ...]
    tag_map: dict[uuid.UUID, list] = {c.id: [] for c in customers}
    for customer_id, tag in rows:
        tag_map[customer_id].append(tag)

    # Attach as transient attribute — CustomerResponse.tags reads this
    for customer in customers:
        customer.tags = tag_map.get(customer.id, [])

    return customers


async def create_customer(
    db: AsyncSession,
    *,
    data: CustomerCreate,
    tenant_id: uuid.UUID,
    created_by: uuid.UUID,
) -> Customer:
    if not data.owner_id:
        data.owner_id = created_by

    await _validate_foreign_keys(db, tenant_id, data.company_id, data.owner_id)

    if data.email:
        duplicate = await customer_repo.exists(
            db, tenant_id=tenant_id, filters={"email": data.email}
        )
        if duplicate:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"A customer with email '{data.email}' already exists.",
            )

    obj_in = data.model_dump(exclude_unset=True)
    customer = await customer_repo.create(
        db, obj_in=obj_in, tenant_id=tenant_id, created_by=created_by
    )
    # Attach empty tags list for a newly-created customer (no tags yet)
    customer.tags = []
    logger.info(f"Customer created: {customer.id} by {created_by} in tenant {tenant_id}")
    return customer


async def list_customers(
    db: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    skip: int = 0,
    limit: int = 50,
    filters: dict | None = None,
    search: str | None = None,
    tag: str | None = None,
    tag_ids: str | None = None,
) -> tuple[list[Customer], int]:
    """
    List customers with optional filters, search, and tag filter.
    Tags are joined and attached to each customer object before returning.
    """
    from sqlalchemy import or_, and_
    from app.models.tag import Tag, CustomerTag

    search_filter = None
    if search:
        search_filter = or_(
            Customer.first_name.ilike(f"%{search}%"),
            Customer.last_name.ilike(f"%{search}%"),
            Customer.email.ilike(f"%{search}%"),
        )

    tag_filter = None
    if tag:
        tag_filter = and_(
            Customer.id == CustomerTag.customer_id,
            CustomerTag.tag_id == Tag.id,
            Tag.name == tag,
            Tag.is_deleted == False,
            CustomerTag.is_deleted == False,
        )

    # Handle tag_ids filtering (comma-separated list of tag IDs)
    tag_ids_filter = None
    if tag_ids:
        try:
            tag_id_list = [uuid.UUID(tid.strip()) for tid in tag_ids.split(',') if tid.strip()]
            if tag_id_list:
                tag_ids_filter = and_(
                    Customer.id == CustomerTag.customer_id,
                    CustomerTag.tag_id.in_(tag_id_list),
                    CustomerTag.is_deleted == False,
                )
        except ValueError:
            # Invalid UUID format, ignore the filter
            pass

    combined_filter = None
    filters_to_combine = []
    if search_filter is not None:
        filters_to_combine.append(search_filter)
    if tag_filter is not None:
        filters_to_combine.append(tag_filter)
    if tag_ids_filter is not None:
        filters_to_combine.append(tag_ids_filter)
    
    if len(filters_to_combine) > 1:
        combined_filter = and_(*filters_to_combine)
    elif len(filters_to_combine) == 1:
        combined_filter = filters_to_combine[0]

    customers, total = await customer_repo.list(
        db,
        tenant_id=tenant_id,
        skip=skip,
        limit=limit,
        filters=filters or {},
        search_filter=combined_filter,
    )

    # Populate tags via batch join — avoids N+1 queries
    customers = await _attach_tags(db, customers)
    return customers, total


async def get_customer(
    db: AsyncSession,
    *,
    customer_id: uuid.UUID,
    tenant_id: uuid.UUID,
) -> Customer:
    customer = await customer_repo.get_or_404(db, id=customer_id, tenant_id=tenant_id)
    # Attach tags from the CustomerTag/Tag join
    customers = await _attach_tags(db, [customer])
    return customers[0]


async def update_customer(
    db: AsyncSession,
    *,
    customer_id: uuid.UUID,
    tenant_id: uuid.UUID,
    data: CustomerUpdate,
    updated_by: uuid.UUID,
    expected_version: int,
) -> Customer:
    await _validate_foreign_keys(db, tenant_id, data.company_id, data.owner_id)

    if data.email:
        existing_customer = await customer_repo.get_or_404(db, id=customer_id, tenant_id=tenant_id)
        if existing_customer.email != data.email:
            duplicate = await customer_repo.exists(db, tenant_id=tenant_id, filters={"email": data.email})
            if duplicate:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"A customer with email '{data.email}' already exists.",
                )

    obj_in = data.model_dump(exclude_unset=True)
    customer = await customer_repo.update(
        db,
        id=customer_id,
        tenant_id=tenant_id,
        obj_in=obj_in,
        updated_by=updated_by,
        expected_version=expected_version,
    )
    # Re-attach tags after update
    customers = await _attach_tags(db, [customer])
    return customers[0]


async def delete_customer(
    db: AsyncSession,
    *,
    customer_id: uuid.UUID,
    tenant_id: uuid.UUID,
    deleted_by: uuid.UUID,
) -> bool:
    return await customer_repo.soft_delete(
        db, id=customer_id, tenant_id=tenant_id, deleted_by=deleted_by
    )
