from app.core.responses import ok, paginated, ApiResponse, ApiListResponse
from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession
import uuid

from app.db.session import get_db
from app.api.dependencies.auth import get_current_user_id, get_current_tenant_id, RoleChecker
from app.schemas.product import ProductCreate, ProductUpdate, ProductResponse, ProductListResponse
from app.services import product_service

router = APIRouter(prefix="/products", tags=["Products & Services"])

_read  = Depends(RoleChecker(["products:read"]))
_write = Depends(RoleChecker(["products:write"]))
_del   = Depends(RoleChecker(["products:delete"]))


@router.get("/")
async def list_products(
    active_only: bool = Query(False, description="Return only active products"),
    category: str | None = Query(None, description="Filter by category"),
    type: str | None = Query(None, description="Filter by type (Product or Service)"),
    search: str | None = Query(None, description="Search by name or SKU"),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    _: None = _read,
):
    """List all products/services in the catalog with optional filters and search."""
    items, total = await product_service.list_products(
        db, tenant_id=tenant_id, skip=skip, limit=limit, 
        active_only=active_only, category=category, type=type, search=search
    )
    return paginated([ProductResponse.model_validate(p) for p in items], total=total, skip=skip, limit=limit)


@router.post("/", response_model=ApiResponse[ProductResponse], status_code=status.HTTP_201_CREATED)
async def create_product(
    payload: ProductCreate,
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    user_id: uuid.UUID = Depends(get_current_user_id),
    _: None = _write,
):
    product = await product_service.create_product(
        db, data=payload, tenant_id=tenant_id, created_by=user_id
    )
    return ok(ProductResponse.model_validate(product).model_dump())


@router.get("/{product_id}", response_model=ApiResponse[ProductResponse])
async def get_product(
    product_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    _: None = _read,
):
    product = await product_service.get_product(db, product_id=product_id, tenant_id=tenant_id)
    return ok(ProductResponse.model_validate(product).model_dump())


@router.put("/{product_id}", response_model=ApiResponse[ProductResponse])
async def update_product(
    product_id: uuid.UUID,
    payload: ProductUpdate,
    expected_version: int = Query(..., description="Current version for optimistic locking"),
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    current_user_id: uuid.UUID = Depends(get_current_user_id),
    _: None = _write,
):
    product = await product_service.update_product(
        db, product_id=product_id, tenant_id=tenant_id,
        data=payload, updated_by=current_user_id, expected_version=expected_version,
    )
    return ok(ProductResponse.model_validate(product).model_dump())


@router.delete("/{product_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_product(
    product_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    current_user_id: uuid.UUID = Depends(get_current_user_id),
    _: None = _del,
):
    await product_service.delete_product(
        db, product_id=product_id, tenant_id=tenant_id, deleted_by=current_user_id
    )
