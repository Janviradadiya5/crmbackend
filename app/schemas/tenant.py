from pydantic import BaseModel, ConfigDict, field_validator, EmailStr

class TenantCreate(BaseModel):
    name: str
    admin_email: EmailStr
    admin_password: str
    admin_first_name: str
    admin_last_name: str

    @field_validator("admin_password")
    @classmethod
    def password_strength(cls, v: str) -> str:
        if len(v) < 8:
            raise ValueError("Password must be at least 8 characters long")
        if not any(c.isupper() for c in v):
            raise ValueError("Password must contain at least one uppercase letter")
        if not any(c.isdigit() for c in v):
            raise ValueError("Password must contain at least one digit")
        return v

class TenantResponse(BaseModel):
    id: str
    name: str
    domain: str | None
    subscription_tier: str
    subscription_status: str

    model_config = ConfigDict(from_attributes=True)
