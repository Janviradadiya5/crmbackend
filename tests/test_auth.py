"""
Auth, Users, Roles & Settings tests.
Covers: JWT login/logout, token invalidation, RBAC enforcement,
        2FA setup, password flow, user invite, role permissions, tenant settings.
"""
import pytest
import uuid
from httpx import AsyncClient


# ── Auth: login / logout / token ─────────────────────────────────────────────

@pytest.mark.asyncio
async def test_login_returns_tokens(client: AsyncClient, test_user):
    resp = await client.post(
        "/api/v1/auth/login",
        data={"username": test_user.email, "password": "TestPassword123!"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert "access_token" in body
    assert "refresh_token" in body
    assert body["token_type"] == "bearer"


@pytest.mark.asyncio
async def test_login_wrong_password_returns_401(client: AsyncClient, test_user):
    resp = await client.post(
        "/api/v1/auth/login",
        data={"username": test_user.email, "password": "WrongPassword!"},
    )
    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_protected_route_without_token_returns_401(client: AsyncClient):
    resp = await client.get("/api/v1/leads/")
    assert resp.status_code == 401
    assert resp.json()["success"] is False


@pytest.mark.asyncio
async def test_refresh_token_cannot_be_used_as_access_token(client: AsyncClient, test_user):
    """Refresh tokens must be rejected on protected routes (token-type guard)."""
    login = await client.post(
        "/api/v1/auth/login",
        data={"username": test_user.email, "password": "TestPassword123!"},
    )
    refresh_token = login.json()["refresh_token"]
    resp = await client.get(
        "/api/v1/leads/",
        headers={"Authorization": f"Bearer {refresh_token}"},
    )
    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_logout_invalidates_token(client: AsyncClient, test_user):
    """After logout, the same access token is rejected (DB token_valid_after check)."""
    login = await client.post(
        "/api/v1/auth/login",
        data={"username": test_user.email, "password": "TestPassword123!"},
    )
    tokens = login.json()
    headers = {"Authorization": f"Bearer {tokens['access_token']}"}

    # Works before logout
    assert (await client.get("/api/v1/auth/me", headers=headers)).status_code == 200

    # Logout
    logout = await client.post(
        "/api/v1/auth/logout",
        json={"refresh_token": tokens["refresh_token"]},
        headers=headers,
    )
    assert logout.status_code == 200

    # Rejected after logout
    assert (await client.get("/api/v1/auth/me", headers=headers)).status_code == 401


@pytest.mark.asyncio
async def test_get_me_returns_user_profile(client: AsyncClient, auth_headers, test_user):
    resp = await client.get("/api/v1/auth/me", headers=auth_headers)
    assert resp.status_code == 200
    assert resp.json()["data"]["email"] == test_user.email


@pytest.mark.asyncio
async def test_forgot_password_always_returns_200(client: AsyncClient):
    """Prevent email enumeration — always 200."""
    for email in ["real@test.com", "noone@nowhere.xyz"]:
        resp = await client.post("/api/v1/auth/forgot-password", json={"email": email})
        assert resp.status_code == 200


@pytest.mark.asyncio
async def test_reset_password_invalid_token_returns_400(client: AsyncClient):
    resp = await client.post(
        "/api/v1/auth/reset-password",
        json={"token": "totally_fake_token_xyz", "new_password": "NewPass123!"},
    )
    assert resp.status_code == 400


@pytest.mark.asyncio
async def test_change_password(client: AsyncClient, auth_headers):
    resp = await client.put(
        "/api/v1/auth/change-password",
        json={"current_password": "TestPassword123!", "new_password": "NewPassword456!"},
        headers=auth_headers,
    )
    assert resp.status_code == 200
    assert resp.json()["success"] is True


# ── Users ─────────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_list_users_paginated(client: AsyncClient, auth_headers):
    resp = await client.get("/api/v1/users/", headers=auth_headers)
    assert resp.status_code == 200
    body = resp.json()
    assert body["success"] is True
    assert isinstance(body["data"], list)
    assert "meta" in body


@pytest.mark.asyncio
async def test_invite_user_creates_account(client: AsyncClient, auth_headers, test_role):
    """Invite is mocked at session level — no real SMTP."""
    resp = await client.post(
        "/api/v1/users/invite",
        json={
            "email": f"invite_{uuid.uuid4().hex[:6]}@testcorp.com",
            "first_name": "Invited",
            "last_name": "User",
            "role_id": str(test_role.id),
        },
        headers=auth_headers,
    )
    assert resp.status_code == 201, resp.text
    assert "user_id" in resp.json()["data"]


@pytest.mark.asyncio
async def test_invite_duplicate_email_returns_409(client: AsyncClient, auth_headers, test_user, test_role):
    resp = await client.post(
        "/api/v1/users/invite",
        json={
            "email": test_user.email,
            "first_name": "Dup",
            "last_name": "User",
            "role_id": str(test_role.id),
        },
        headers=auth_headers,
    )
    assert resp.status_code == 409


@pytest.mark.asyncio
async def test_cannot_deactivate_yourself(client: AsyncClient, auth_headers, test_user):
    resp = await client.delete(f"/api/v1/users/{test_user.id}", headers=auth_headers)
    assert resp.status_code == 403


# ── Roles & RBAC ─────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_list_roles(client: AsyncClient, auth_headers):
    resp = await client.get("/api/v1/roles/", headers=auth_headers)
    assert resp.status_code == 200
    assert isinstance(resp.json()["data"], list)


@pytest.mark.asyncio
async def test_create_role(client: AsyncClient, auth_headers):
    resp = await client.post(
        "/api/v1/roles/",
        json={"name": "Custom Role", "permissions": ["leads:read", "deals:read"]},
        headers=auth_headers,
    )
    assert resp.status_code == 201
    data = resp.json()["data"]
    assert "leads:read" in data["permissions"]
    assert data["version"] == 1


@pytest.mark.asyncio
async def test_rbac_user_without_permission_gets_403(
    client: AsyncClient, db, test_tenant, test_role
):
    """User with only leads:read cannot access settings."""
    from app.models.user import User
    from app.models.role import Role
    from app.core.security import get_password_hash

    limited_role = Role(
        id=uuid.uuid4(), tenant_id=test_tenant.id,
        name="Limited", permissions=["leads:read"],
    )
    db.add(limited_role)
    limited_user = User(
        id=uuid.uuid4(), tenant_id=test_tenant.id,
        email=f"limited_{uuid.uuid4().hex[:6]}@test.com",
        hashed_password=get_password_hash("TestPassword123!"),
        role_id=limited_role.id, first_name="L", last_name="U", is_active=True,
    )
    db.add(limited_user)
    await db.commit()

    login = await client.post(
        "/api/v1/auth/login",
        data={"username": limited_user.email, "password": "TestPassword123!"},
    )
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

    assert (await client.get("/api/v1/leads/", headers=headers)).status_code == 200
    assert (await client.get("/api/v1/settings/", headers=headers)).status_code == 403


# ── Tenant Settings ───────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_get_settings_returns_defaults(client: AsyncClient, auth_headers):
    resp = await client.get("/api/v1/settings/", headers=auth_headers)
    assert resp.status_code == 200
    data = resp.json()["data"]
    assert "currency" in data
    assert "timezone" in data
    assert "tax_rate" in data


@pytest.mark.asyncio
async def test_update_settings(client: AsyncClient, auth_headers):
    get = await client.get("/api/v1/settings/", headers=auth_headers)
    version = get.json()["data"]["version"]

    update = await client.put(
        "/api/v1/settings/",
        json={"currency": "EUR", "timezone": "Europe/Berlin", "tax_rate": 0.20},
        params={"expected_version": version},
        headers=auth_headers,
    )
    assert update.status_code == 200
    data = update.json()["data"]
    assert data["currency"] == "EUR"
    assert data["tax_rate"] == pytest.approx(0.20)


@pytest.mark.asyncio
async def test_settings_stale_version_returns_409(client: AsyncClient, auth_headers):
    get = await client.get("/api/v1/settings/", headers=auth_headers)
    old_version = get.json()["data"]["version"]

    await client.put(
        "/api/v1/settings/",
        json={"currency": "GBP"},
        params={"expected_version": old_version},
        headers=auth_headers,
    )
    resp = await client.put(
        "/api/v1/settings/",
        json={"currency": "JPY"},
        params={"expected_version": old_version},
        headers=auth_headers,
    )
    assert resp.status_code == 409
