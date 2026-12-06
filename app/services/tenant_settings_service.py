"""Tenant Settings Service — one settings row per tenant."""
import uuid
import logging
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.db.repository import GenericRepository
from app.models.tenant_settings import TenantSettings
from app.schemas.tenant_settings import TenantSettingsUpdate

logger = logging.getLogger(__name__)
settings_repo = GenericRepository(TenantSettings)


async def get_or_create_settings(
    db: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    user_id: uuid.UUID,
) -> TenantSettings:
    """Return existing settings row, or auto-create defaults on first call."""
    result = await db.execute(
        select(TenantSettings).where(
            TenantSettings.tenant_id == tenant_id,
            TenantSettings.is_deleted == False,
        )
    )
    row = result.scalar_one_or_none()
    if row:
        return row
    return await settings_repo.create(
        db,
        obj_in={"company_name": None, "currency": "USD", "timezone": "UTC"},
        tenant_id=tenant_id,
        created_by=user_id,
    )


async def update_settings(
    db: AsyncSession,
    *,
    settings: TenantSettings,
    data: TenantSettingsUpdate,
    tenant_id: uuid.UUID,
    user_id: uuid.UUID,
    expected_version: int,
) -> TenantSettings:
    return await settings_repo.update(
        db,
        id=settings.id,
        tenant_id=tenant_id,
        obj_in=data,
        updated_by=user_id,
        expected_version=expected_version,
    )
