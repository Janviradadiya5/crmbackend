from pydantic import BaseModel, ConfigDict, EmailStr, field_validator
import uuid

class UserCreate(BaseModel):
    """Used by Admin to invite a new user to the tenant."""
    email: str
    first_name: str
    last_name: str
    phone: str | None = None
    role_id: uuid.UUID

class UserUpdate(BaseModel):
    """Partial update — all fields optional."""
    first_name: str | None = None
    last_name: str | None = None
    phone: str | None = None
    role_id: uuid.UUID | None = None
    profile_picture_url: str | None = None
    email_signature: str | None = None
    is_active: bool | None = None

class UserDeactivate(BaseModel):
    """Explicit schema for disabling a user account."""
    is_active: bool = False

class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str

    @field_validator("new_password")
    @classmethod
    def password_strength(cls, v: str) -> str:
        if len(v) < 8:
            raise ValueError("Password must be at least 8 characters long")
        if not any(c.isupper() for c in v):
            raise ValueError("Password must contain at least one uppercase letter")
        if not any(c.isdigit() for c in v):
            raise ValueError("Password must contain at least one digit")
        return v

class ForgotPasswordRequest(BaseModel):
    email: str

class ResetPasswordRequest(BaseModel):
    token: str
    new_password: str

    @field_validator("new_password")
    @classmethod
    def password_strength(cls, v: str) -> str:
        if len(v) < 8:
            raise ValueError("Password must be at least 8 characters")
        return v

class UserResponse(BaseModel):
    id: uuid.UUID
    email: str
    first_name: str
    last_name: str
    phone: str | None
    is_active: bool
    is_online: bool
    two_factor_enabled: bool = False
    profile_picture_url: str | None
    email_signature: str | None
    role_id: uuid.UUID
    tenant_id: uuid.UUID
    version: int
    permissions: list[str] = []
    last_active_at: str | None = None

    model_config = ConfigDict(from_attributes=True)

class UserListResponse(BaseModel):
    items: list[UserResponse]
    total: int
    skip: int
    limit: int
