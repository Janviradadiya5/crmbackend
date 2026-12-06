"""
Master test conftest.

- crm_db_test is the isolated test database (separate from crm_db).
- Redis, TaskIQ broker, and email tasks are mocked (no real connections).
- Tests run inside the Docker container:
    docker exec crm_backend python -m pytest tests/ -v
"""
import uuid
import os
import pytest
import pytest_asyncio
from unittest.mock import AsyncMock, patch
from httpx import AsyncClient, ASGITransport
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from sqlalchemy.pool import NullPool
from sqlalchemy import text
from typing import AsyncGenerator

TEST_DB_URL = os.environ.get(
    "TEST_DB_URL",
    "postgresql+asyncpg://crm_user:crm_password@db:5432/crm_db_test",
)

_TABLES = [
    "audit_logs", "activities", "automation_history", "dead_letter_jobs",
    "email_tracking_events", "email_messages", "import_jobs",
    "line_items", "payments", "ticket_replies", "attachments",
    "notifications", "tasks", "invitations", "tickets", "quotations",
    "invoices", "deals", "leads", "contacts", "customers", "companies",
    "customer_tags", "tags", "products_services", "automation_rules",
    "scheduled_reports", "email_accounts", "email_templates",
    "tenant_settings", "login_history", "field_permissions",
    "canned_responses",
    "users", "roles", "tenants",
]
_TRUNCATE_SQL = f"TRUNCATE TABLE {', '.join(_TABLES)} CASCADE"


async def _truncate(url: str) -> None:
    """Truncate all data tables using a fresh NullPool engine."""
    eng = create_async_engine(url, echo=False, poolclass=NullPool)
    try:
        async with eng.begin() as conn:
            await conn.execute(text(_TRUNCATE_SQL))
    except Exception:
        pass
    finally:
        await eng.dispose()


# ── Session-level mocks — no real Redis / TaskIQ / SMTP ──────────────────────

@pytest.fixture(scope="session", autouse=True)
def patch_redis():
    with patch("app.core.redis_client.is_token_blacklisted",
               new_callable=AsyncMock, return_value=False), \
         patch("app.core.redis_client.blacklist_token",
               new_callable=AsyncMock, return_value=None), \
         patch("app.core.redis_client.close_redis_connections",
               new_callable=AsyncMock, return_value=None), \
         patch("app.services.auth_service.is_token_blacklisted",
               new_callable=AsyncMock, return_value=False), \
         patch("app.services.auth_service.blacklist_token",
               new_callable=AsyncMock, return_value=None):
        yield


@pytest.fixture(scope="session", autouse=True)
def patch_broker():
    with patch("app.tasks.broker.broker.startup", new_callable=AsyncMock), \
         patch("app.tasks.broker.broker.shutdown", new_callable=AsyncMock):
        yield


@pytest.fixture(scope="session", autouse=True)
def patch_email():
    with patch("app.tasks.emails.send_email_task.kiq",
               new_callable=AsyncMock, return_value=None):
        yield


# ── Per-test fixtures ─────────────────────────────────────────────────────────

@pytest_asyncio.fixture
async def db() -> AsyncGenerator[AsyncSession, None]:
    """
    Provide a fresh AsyncSession per test.
    Truncates all data tables BEFORE the test (pre-clean) so stale data from a
    previously-crashed test or parallel file cannot leak in and cause
    MultipleResultsFound errors on queries that expect a unique row.
    Also truncates AFTER the test for good measure.
    """
    eng = create_async_engine(TEST_DB_URL, echo=False, poolclass=NullPool)
    factory = async_sessionmaker(eng, class_=AsyncSession, expire_on_commit=False)

    # Pre-test truncation — guarantees a truly empty DB regardless of prior state
    try:
        async with eng.begin() as conn:
            await conn.execute(text(_TRUNCATE_SQL))
    except Exception:
        pass  # Tables may not exist yet on very first run (before migrations)

    async with factory() as session:
        yield session

    # Post-test truncation — leaves DB clean for the next test
    try:
        async with eng.begin() as conn:
            await conn.execute(text(_TRUNCATE_SQL))
    except Exception:
        pass
    await eng.dispose()


@pytest_asyncio.fixture
async def client(db: AsyncSession) -> AsyncGenerator[AsyncClient, None]:
    from app.main import app
    from app.db.session import get_db

    async def _override():
        yield db

    app.dependency_overrides[get_db] = _override
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        yield ac
    app.dependency_overrides.clear()


# ── Seed fixtures ─────────────────────────────────────────────────────────────

@pytest_asyncio.fixture
async def test_tenant(db):
    from app.models.tenant import Tenant, SubscriptionTier, SubscriptionStatus
    t = Tenant(
        id=uuid.uuid4(), name="Test Corp",
        subscription_tier=SubscriptionTier.PRO.value,
        subscription_status=SubscriptionStatus.ACTIVE.value,
    )
    db.add(t)
    await db.commit()
    return t


@pytest_asyncio.fixture
async def test_role(db, test_tenant):
    from app.models.role import Role
    r = Role(
        id=uuid.uuid4(), tenant_id=test_tenant.id, name="Admin",
        permissions=[
            "leads:read", "leads:write", "leads:delete",
            "deals:read", "deals:write", "deals:delete",
            "customers:read", "customers:write", "customers:delete",
            "companies:read", "companies:write", "companies:delete",
            "contacts:read", "contacts:write", "contacts:delete",
            "tasks:read", "tasks:write", "tasks:delete",
            "activities:read", "activities:write",
            "invoices:read", "invoices:write", "invoices:delete",
            "quotations:read", "quotations:write", "quotations:delete",
            "tickets:read", "tickets:write", "tickets:delete",
            "reports:read", "reports:write", "reports:delete",
            "automations:read", "automations:write",
            "audit:read",
            "settings:read", "settings:write",
            "attachments:read", "attachments:write", "attachments:delete",
            "notifications:read", "notifications:write",
            "users:read", "users:write", "users:delete", "users:invite",
            "roles:read", "roles:write", "roles:delete",
            "products:read", "products:write", "products:delete",
            "emails:read", "emails:write",
            "imports:read", "imports:write",
            "tags:read", "tags:write", "tags:delete",
        ],
    )
    db.add(r)
    await db.commit()
    return r


@pytest_asyncio.fixture
async def test_user(db, test_tenant, test_role):
    from app.models.user import User
    from app.core.security import get_password_hash
    u = User(
        id=uuid.uuid4(), tenant_id=test_tenant.id,
        email="admin@testcorp.com",
        hashed_password=get_password_hash("TestPassword123!"),
        first_name="Admin", last_name="User",
        role_id=test_role.id, is_active=True,
    )
    db.add(u)
    await db.commit()
    return u


@pytest_asyncio.fixture
async def auth_headers(client, test_user):
    resp = await client.post(
        "/api/v1/auth/login",
        data={"username": test_user.email, "password": "TestPassword123!"},
    )
    assert resp.status_code == 200, f"Login failed: {resp.text}"
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}
