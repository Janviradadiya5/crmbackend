from pydantic import BaseModel, ConfigDict, Field
from typing import Literal
import uuid

PRODUCT_TYPES = Literal["Product", "Service"]


class ProductCreate(BaseModel):
    name: str
    type: PRODUCT_TYPES = "Product"
    category: str | None = None
    sku: str | None = None
    description: str | None = None
    unit_price: float = Field(0.0, ge=0.0)
    tax_rate: float = Field(0.0, ge=0.0, le=1.0, description="Decimal, e.g. 0.18 = 18%")
    is_active: bool = True


class ProductUpdate(BaseModel):
    name: str | None = None
    type: PRODUCT_TYPES | None = None
    category: str | None = None
    sku: str | None = None
    description: str | None = None
    unit_price: float | None = Field(None, ge=0.0)
    tax_rate: float | None = Field(None, ge=0.0, le=1.0)
    is_active: bool | None = None


class ProductResponse(BaseModel):
    id: uuid.UUID
    name: str
    type: str
    category: str | None
    sku: str | None
    description: str | None
    unit_price: float
    tax_rate: float
    is_active: bool
    tenant_id: uuid.UUID
    version: int

    model_config = ConfigDict(from_attributes=True)


class ProductListResponse(BaseModel):
    items: list[ProductResponse]
    total: int
    skip: int
    limit: int
