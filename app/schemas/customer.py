from pydantic import BaseModel, ConfigDict, EmailStr
import uuid
from typing import Literal

from .company import AddressSchema


class CustomerCreate(BaseModel):
    first_name: str
    last_name: str
    email: str
    phone: str | None = None
    company_id: uuid.UUID | None = None
    job_title: str | None = None
    address: AddressSchema | None = None
    owner_id: uuid.UUID | None = None
    status: Literal["Active", "Inactive"] = "Active"
    # `tags` removed — Customer.tags column was dropped in migration 0023.
    # Use POST /tags/customers/{customer_id} to attach tags via CustomerTag.


class CustomerUpdate(BaseModel):
    first_name: str | None = None
    last_name: str | None = None
    email: str | None = None
    phone: str | None = None
    company_id: uuid.UUID | None = None
    job_title: str | None = None
    address: AddressSchema | None = None
    owner_id: uuid.UUID | None = None
    status: Literal["Active", "Inactive"] | None = None
    # `tags` removed — use /tags/customers/{customer_id} for tag management.
    expected_version: int | None = None


class CustomerTagResponse(BaseModel):
    """Slim tag representation embedded in CustomerResponse."""
    id: uuid.UUID
    name: str
    color: str | None = None

    model_config = ConfigDict(from_attributes=True)


class CustomerResponse(BaseModel):
    id: uuid.UUID
    first_name: str
    last_name: str
    email: str
    phone: str | None = None
    company_id: uuid.UUID | None = None
    job_title: str | None = None
    address: AddressSchema | None = None
    owner_id: uuid.UUID | None = None
    status: str
    # tags is a computed/joined list populated by the service layer via
    # CustomerTag → Tag; it is NOT a DB column on customers.
    tags: list[CustomerTagResponse] = []
    tenant_id: uuid.UUID
    version: int

    model_config = ConfigDict(from_attributes=True)


class CustomerListResponse(BaseModel):
    items: list[CustomerResponse]
    total: int
    skip: int
    limit: int
