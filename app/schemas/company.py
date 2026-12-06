from pydantic import BaseModel, ConfigDict, EmailStr, HttpUrl
import uuid

class AddressSchema(BaseModel):
    street: str | None = None
    city: str | None = None
    state: str | None = None
    zip: str | None = None
    country: str | None = None

class CompanyCreate(BaseModel):
    name: str
    industry: str | None = "Unknown"
    website: str | None = None # Using simple string since HTTPUrl parsing is strict, but can be updated to HttpUrl if strictly enforced
    email: str | None = None
    phone: str | None = None
    address: AddressSchema | None = None
    annual_revenue: float | None = None
    owner_id: uuid.UUID | None = None
    primary_contact_id: uuid.UUID | None = None

class CompanyUpdate(BaseModel):
    name: str | None = None
    industry: str | None = None
    website: str | None = None
    email: str | None = None
    phone: str | None = None
    address: AddressSchema | None = None
    annual_revenue: float | None = None
    owner_id: uuid.UUID | None = None
    primary_contact_id: uuid.UUID | None = None

class CompanyResponse(BaseModel):
    id: uuid.UUID
    name: str
    industry: str
    website: str | None
    email: str | None
    phone: str | None
    address: AddressSchema | None
    annual_revenue: float | None
    owner_id: uuid.UUID | None
    primary_contact_id: uuid.UUID | None
    tenant_id: uuid.UUID
    version: int

    model_config = ConfigDict(from_attributes=True)

class CompanyListResponse(BaseModel):
    items: list[CompanyResponse]
    total: int
    skip: int
    limit: int
