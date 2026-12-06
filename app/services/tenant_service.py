import uuid
import secrets
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from fastapi import HTTPException, status
import logging

from app.models.tenant import Tenant
from app.models.role import Role
from app.models.user import User
from app.schemas.tenant import TenantCreate
from app.core.security import get_password_hash

logger = logging.getLogger(__name__)

# Default permissions granted to the first Admin of a new tenant.
# Must stay in sync with VALID_PERMISSIONS in app/schemas/role.py
ADMIN_PERMISSIONS = [
    "leads:read", "leads:write", "leads:delete",
    "customers:read", "customers:write", "customers:delete",
    "companies:read", "companies:write", "companies:delete",
    "contacts:read", "contacts:write", "contacts:delete",
    "deals:read", "deals:write", "deals:delete",
    "tasks:read", "tasks:write", "tasks:delete",
    "quotations:read", "quotations:write", "quotations:delete",
    "invoices:read", "invoices:write", "invoices:delete",
    "tickets:read", "tickets:write", "tickets:delete",
    "reports:read", "reports:write", "reports:delete",
    "users:read", "users:write", "users:delete", "users:invite",
    "roles:read", "roles:write", "roles:delete",
    "settings:read", "settings:write",
    "products:read", "products:write", "products:delete",
    "attachments:read", "attachments:write", "attachments:delete",
    "activities:read", "activities:write",
    "audit:read",
    "emails:read", "emails:write",
    "imports:read", "imports:write",
    "notifications:read", "notifications:write",
    "automations:read", "automations:write",
    "tags:read", "tags:write", "tags:delete",
]

# Manager: team-level full access, no user/role/settings delete
MANAGER_PERMISSIONS = [
    "leads:read", "leads:write", "leads:delete",
    "customers:read", "customers:write", "customers:delete",
    "companies:read", "companies:write", "companies:delete",
    "contacts:read", "contacts:write",
    "deals:read", "deals:write", "deals:delete",
    "tasks:read", "tasks:write", "tasks:delete",
    "quotations:read", "quotations:write",
    "invoices:read", "invoices:write",
    "tickets:read", "tickets:write",
    "reports:read", "reports:write",
    "users:read", "users:write", "users:invite",
    "roles:read",
    "settings:read",
    "products:read", "products:write", "products:delete",
    "attachments:read", "attachments:write", "attachments:delete",
    "activities:read", "activities:write",
    "audit:read",
    "emails:read", "emails:write",
    "imports:read", "imports:write",
    "notifications:read",
    "automations:read",
    "tags:read", "tags:write",
]

# Sales: owns leads/deals/quotes, read-only on invoices
SALES_PERMISSIONS = [
    "leads:read", "leads:write", "leads:delete",
    "customers:read", "customers:write",
    "companies:read", "companies:write",
    "contacts:read", "contacts:write",
    "deals:read", "deals:write", "deals:delete",
    "tasks:read", "tasks:write",
    "quotations:read", "quotations:write",
    "invoices:read",
    "reports:read",
    "products:read",
    "attachments:read", "attachments:write",
    "activities:read", "activities:write",
    "emails:read", "emails:write",
    "notifications:read",
    "tags:read",
]

# Support: tickets + tasks + customers read-only
SUPPORT_PERMISSIONS = [
    "customers:read",
    "tickets:read", "tickets:write", "tickets:delete",
    "tasks:read", "tasks:write",
    "activities:read", "activities:write",
    "reports:read",
    "attachments:read", "attachments:write",
    "audit:read",
    "emails:read", "emails:write",
    "notifications:read",
    "tags:read",
]

async def register_new_tenant(db: AsyncSession, data: TenantCreate) -> dict:
    """
    Onboards a new company (Tenant) onto the SaaS platform.
    Creates: Tenant -> Admin/Manager/Sales/Support Roles -> Admin User in a single atomic transaction.
    Email must be globally unique across all tenants (serves as the login credential).
    """
    # Enforce globally unique email across all tenants
    existing = await db.execute(
        select(User.id).where(User.email == data.admin_email)
    )
    if existing.scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists."
        )

    try:
        # 1. Create the Tenant
        api_key = secrets.token_urlsafe(32)
        tenant = Tenant(name=data.name, api_key=api_key)
        db.add(tenant)
        await db.flush()  # Get tenant.id without committing

        # 2. Create default roles for this tenant
        admin_role = Role(
            tenant_id=tenant.id,
            name="Admin",
            description="Full system access",
            permissions=ADMIN_PERMISSIONS,
        )
        db.add(admin_role)
        await db.flush()

        manager_role = Role(
            tenant_id=tenant.id,
            name="Manager",
            description="Team management with limited user/role/settings access",
            permissions=MANAGER_PERMISSIONS,
        )
        db.add(manager_role)
        await db.flush()

        sales_role = Role(
            tenant_id=tenant.id,
            name="Sales",
            description="Sales team - leads, deals, quotations, invoices",
            permissions=SALES_PERMISSIONS,
        )
        db.add(sales_role)
        await db.flush()

        support_role = Role(
            tenant_id=tenant.id,
            name="Support",
            description="Support team - tickets, activities, customer communication",
            permissions=SUPPORT_PERMISSIONS,
        )
        db.add(support_role)
        await db.flush()

        # 3. Create the Admin User
        admin_user = User(
            tenant_id=tenant.id,
            role_id=admin_role.id,
            email=data.admin_email,
            hashed_password=get_password_hash(data.admin_password),
            first_name=data.admin_first_name,
            last_name=data.admin_last_name,
        )
        db.add(admin_user)
        await db.commit()
        await db.refresh(tenant)
        logger.info(f"New tenant registered: {tenant.id} ({tenant.name}) with 4 default roles")
        return {"tenant_id": str(tenant.id), "message": f"Tenant '{tenant.name}' registered successfully."}

    except HTTPException:
        raise  # Re-raise known HTTPExceptions cleanly
    except Exception as exc:
        await db.rollback()
        logger.error(f"Tenant registration failed: {exc}")
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Registration failed. Please try again.")
