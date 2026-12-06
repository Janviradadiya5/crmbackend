"""
ProductService — Business logic for Products/Services catalog.
Composes GenericRepository.
"""
import uuid
import logging
from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.repository import GenericRepository
from app.models.product import Product
from app.schemas.product import ProductCreate, ProductUpdate

logger = logging.getLogger(__name__)
product_repo = GenericRepository(Product)


async def create_product(
    db: AsyncSession,
    *,
    data: ProductCreate,
    tenant_id: uuid.UUID,
    created_by: uuid.UUID,
) -> Product:
    # SKU uniqueness check within tenant
    if data.sku:
        duplicate = await product_repo.exists(db, tenant_id=tenant_id, filters={"sku": data.sku})
        if duplicate:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"A product with SKU '{data.sku}' already exists.",
            )
    obj_in = data.model_dump(exclude_unset=True)
    product = await product_repo.create(db, obj_in=obj_in, tenant_id=tenant_id, created_by=created_by)
    logger.info(f"Product created: {product.id} by {created_by} in tenant {tenant_id}")
    return product


async def list_products(
    db: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    skip: int = 0,
    limit: int = 50,
    active_only: bool = False,
    category: str | None = None,
    type: str | None = None,
    search: str | None = None,
) -> tuple[list[Product], int]:
    """
    List products with optional filters and search.
    Filters: is_active (if active_only=True), category, type
    Search: searches across name and sku
    """
    from sqlalchemy import or_
    
    filters = {}
    if active_only:
        filters["is_active"] = True
    if category:
        filters["category"] = category
    if type:
        filters["type"] = type

    # Build search filter if provided
    search_filter = None
    if search:
        search_filter = or_(
            Product.name.ilike(f"%{search}%"),
            Product.sku.ilike(f"%{search}%"),
        )
    
    return await product_repo.list(
        db, 
        tenant_id=tenant_id, 
        skip=skip, 
        limit=limit, 
        filters=filters,
        search_filter=search_filter
    )


async def get_product(
    db: AsyncSession,
    *,
    product_id: uuid.UUID,
    tenant_id: uuid.UUID,
) -> Product:
    return await product_repo.get_or_404(db, id=product_id, tenant_id=tenant_id)


async def update_product(
    db: AsyncSession,
    *,
    product_id: uuid.UUID,
    tenant_id: uuid.UUID,
    data: ProductUpdate,
    updated_by: uuid.UUID,
    expected_version: int,
) -> Product:
    if data.sku:
        existing = await product_repo.get_or_404(db, id=product_id, tenant_id=tenant_id)
        if existing.sku != data.sku:
            duplicate = await product_repo.exists(db, tenant_id=tenant_id, filters={"sku": data.sku})
            if duplicate:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"A product with SKU '{data.sku}' already exists.",
                )
    obj_in = data.model_dump(exclude_unset=True)
    return await product_repo.update(
        db, id=product_id, tenant_id=tenant_id, obj_in=obj_in,
        updated_by=updated_by, expected_version=expected_version,
    )


async def delete_product(
    db: AsyncSession,
    *,
    product_id: uuid.UUID,
    tenant_id: uuid.UUID,
    deleted_by: uuid.UUID,
) -> bool:
    return await product_repo.soft_delete(db, id=product_id, tenant_id=tenant_id, deleted_by=deleted_by)
