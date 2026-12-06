from pydantic import BaseModel, ConfigDict, EmailStr
import uuid


class ContactCreate(BaseModel):
    first_name: str
    last_name: str
    email: str
    phone: str | None = None
    job_title: str | None = None
    company_id: uuid.UUID | None = None
    is_primary: bool = False


class ContactUpdate(BaseModel):
    first_name: str | None = None
    last_name: str | None = None
    email: str | None = None
    phone: str | None = None
    job_title: str | None = None
    is_primary: bool | None = None


class ContactResponse(BaseModel):
    id: uuid.UUID
    first_name: str
    last_name: str
    email: str
    phone: str | None
    job_title: str | None
    company_id: uuid.UUID | None
    is_primary: bool
    tenant_id: uuid.UUID
    version: int

    model_config = ConfigDict(from_attributes=True)


class ContactListResponse(BaseModel):
    items: list[ContactResponse]
    total: int
    skip: int
    limit: int
