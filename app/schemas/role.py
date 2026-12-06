from pydantic import BaseModel, ConfigDict
import uuid

# Canonical permission strings used across the system.
# MUST stay in sync with ADMIN/MANAGER/SALES/SUPPORT_PERMISSIONS in tenant_service.py
VALID_PERMISSIONS = [
    # Core CRM
    "leads:read", "leads:write", "leads:delete",
    "customers:read", "customers:write", "customers:delete",
    "companies:read", "companies:write", "companies:delete",
    "contacts:read", "contacts:write", "contacts:delete",
    "deals:read", "deals:write", "deals:delete",
    "tasks:read", "tasks:write", "tasks:delete",
    "activities:read", "activities:write",
    # Finance
    "quotations:read", "quotations:write", "quotations:delete",
    "invoices:read", "invoices:write", "invoices:delete",
    "products:read", "products:write", "products:delete",
    # Support
    "tickets:read", "tickets:write", "tickets:delete",
    # Analytics
    "reports:read", "reports:write", "reports:delete",
    # Platform administration
    "users:read", "users:write", "users:delete", "users:invite",
    "roles:read", "roles:write", "roles:delete",
    "settings:read", "settings:write",
    "attachments:read", "attachments:write", "attachments:delete",
    "audit:read",
    "notifications:read", "notifications:write",
    "emails:read", "emails:write",
    "imports:read", "imports:write",
    "automations:read", "automations:write",
    "tags:read", "tags:write", "tags:delete",
]


class RoleCreate(BaseModel):
    name: str
    description: str | None = None
    permissions: list[str] = []


class RoleUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    permissions: list[str] | None = None


class RoleResponse(BaseModel):
    id: uuid.UUID
    name: str
    description: str | None
    permissions: list[str]
    tenant_id: uuid.UUID
    version: int

    model_config = ConfigDict(from_attributes=True)
