from typing import Any, List, Optional
from pydantic import BaseModel, ConfigDict, Field, field_serializer
import uuid
from datetime import datetime


class TenantSettingsUpdate(BaseModel):
    company_name: str | None = None
    currency: str | None = None
    timezone: str | None = None
    # Default tax rate (0.0 – 1.0, e.g. 0.18 for 18%)
    tax_rate: float | None = Field(None, ge=0.0, le=1.0)
    # Lead assignment strategy, e.g. {"strategy": "round_robin", "user_ids": [...]}
    lead_assignment_rules: dict[str, Any] | None = None
    smtp_config: dict[str, Any] | None = None
    branding: dict[str, Any] | None = None


class TenantSettingsResponse(BaseModel):
    id: uuid.UUID
    tenant_id: uuid.UUID
    company_name: str | None
    currency: str
    timezone: str
    tax_rate: float
    lead_assignment_rules: dict[str, Any] | None
    smtp_config: dict[str, Any] | None
    branding: dict[str, Any] | None
    version: int
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)

    @field_serializer('smtp_config')
    def mask_smtp_password(self, smtp_config: dict[str, Any] | None, _info) -> dict[str, Any] | None:
        """Mask SMTP password in the response."""
        if not smtp_config:
            return None
        # Return a copy with masked password
        masked = smtp_config.copy()
        if 'password' in masked and masked['password']:
            masked['password'] = '••••••••'
        return masked
