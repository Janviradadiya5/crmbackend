"""
Database layer tests — Repository, multi-tenancy, optimistic locking, soft delete.
These test the core DB guarantees that every module depends on.
"""
import uuid
import pytest
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from app.db.repository import GenericRepository
from app.models.lead import Lead


# ── Repository CRUD ───────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_repository_crud(db: AsyncSession, test_tenant, test_user):
    repo = GenericRepository(Lead)

    # Create
    lead = await repo.create(
        db,
        obj_in={"first_name": "Test CRUD", "email": "test@crud.com"},
        tenant_id=test_tenant.id,
        created_by=test_user.id,
    )
    assert lead.id is not None
    assert lead.first_name == "Test CRUD"
    assert lead.version == 1

    # Read
    fetched = await repo.get(db, id=lead.id, tenant_id=test_tenant.id)
    assert fetched.id == lead.id
    assert fetched.email == "test@crud.com"

    # Update
    updated = await repo.update(
        db,
        id=lead.id,
        tenant_id=test_tenant.id,
        obj_in={"first_name": "Updated CRUD"},
        updated_by=test_user.id,
        expected_version=lead.version,
    )
    assert updated.first_name == "Updated CRUD"
    assert updated.version == 2

    # List
    items, total = await repo.list(db, tenant_id=test_tenant.id, limit=10)
    assert total >= 1
    assert any(i.id == lead.id for i in items)


# ── Soft Delete ───────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_soft_delete_preserves_row(db: AsyncSession, test_tenant, test_user):
    repo = GenericRepository(Lead)

    lead = await repo.create(
        db,
        obj_in={"first_name": "To Delete"},
        tenant_id=test_tenant.id,
        created_by=test_user.id,
    )
    assert lead.is_deleted is False

    await repo.soft_delete(
        db, id=lead.id, tenant_id=test_tenant.id, deleted_by=test_user.id
    )

    # Standard get returns None (filtered out)
    assert await repo.get(db, id=lead.id, tenant_id=test_tenant.id) is None

    # Raw query shows row still exists with is_deleted=True
    result = await db.execute(select(Lead).where(Lead.id == lead.id))
    raw = result.scalars().first()
    assert raw is not None
    assert raw.is_deleted is True
    assert raw.deleted_by == test_user.id
    assert raw.deleted_at is not None


# ── Optimistic Locking ────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_optimistic_locking_prevents_lost_updates(db: AsyncSession, test_tenant, test_user):
    repo = GenericRepository(Lead)

    lead = await repo.create(
        db,
        obj_in={"first_name": "V1"},
        tenant_id=test_tenant.id,
        created_by=test_user.id,
    )
    assert lead.version == 1

    updated = await repo.update(
        db, id=lead.id, tenant_id=test_tenant.id,
        obj_in={"first_name": "V2"},
        updated_by=test_user.id, expected_version=1,
    )
    assert updated.version == 2

    # Stale update with old version raises 409
    with pytest.raises(HTTPException) as exc_info:
        await repo.update(
            db, id=updated.id, tenant_id=test_tenant.id,
            obj_in={"first_name": "V3"},
            updated_by=test_user.id, expected_version=1,  # stale
        )
    assert exc_info.value.status_code == 409


# ── Multi-tenant Isolation ────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_tenant_isolation(db: AsyncSession, test_tenant, test_user):
    from app.models.tenant import Tenant, SubscriptionTier, SubscriptionStatus

    tenant2 = Tenant(
        id=uuid.uuid4(), name="Other Corp",
        subscription_tier=SubscriptionTier.FREE,
        subscription_status=SubscriptionStatus.TRIAL,
    )
    db.add(tenant2)
    await db.commit()

    repo = GenericRepository(Lead)

    lead1 = await repo.create(
        db, obj_in={"first_name": "T1", "status": "New"},
        tenant_id=test_tenant.id, created_by=test_user.id,
    )
    lead2 = await repo.create(
        db, obj_in={"first_name": "T2", "status": "New"},
        tenant_id=tenant2.id, created_by=test_user.id,
    )

    # Tenant 1 only sees its own lead
    items1, total1 = await repo.list(db, tenant_id=test_tenant.id)
    assert total1 == 1
    assert items1[0].id == lead1.id

    # Tenant 2 only sees its own lead
    items2, total2 = await repo.list(db, tenant_id=tenant2.id)
    assert total2 == 1
    assert items2[0].id == lead2.id

    # Cross-tenant GET returns None
    assert await repo.get(db, id=lead2.id, tenant_id=test_tenant.id) is None
