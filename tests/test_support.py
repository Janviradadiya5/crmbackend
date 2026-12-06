"""
Support tests: Tickets, Activities/Timeline, Notifications.
Covers: Ticket CRUD, replies, internal notes, SLA, resolution time,
        activity logging, notification mark-read.
"""
import pytest
import uuid
from httpx import AsyncClient


# ── TICKETS ───────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_ticket_full_lifecycle(client: AsyncClient, auth_headers):
    # Create
    resp = await client.post(
        "/api/v1/tickets/",
        json={"subject": "Login broken", "description": "Cannot login",
              "priority": "High"},
        headers=auth_headers,
    )
    assert resp.status_code == 201, resp.text
    ticket = resp.json()["data"]
    ticket_id = ticket["id"]
    assert ticket["status"] == "Open"
    assert ticket["sla_due_date"] is not None  # Auto-set for High priority

    # Add reply
    reply = await client.post(
        f"/api/v1/tickets/{ticket_id}/replies",
        json={"reply_text": "We are investigating.", "is_internal_note": False},
        headers=auth_headers,
    )
    assert reply.status_code == 201
    assert reply.json()["data"]["is_internal_note"] is False

    # Add internal note
    note = await client.post(
        f"/api/v1/tickets/{ticket_id}/replies",
        json={"reply_text": "Escalate to L2.", "is_internal_note": True},
        headers=auth_headers,
    )
    assert note.status_code == 201
    assert note.json()["data"]["is_internal_note"] is True

    # Resolve — sets resolution_time_minutes
    get = await client.get(f"/api/v1/tickets/{ticket_id}", headers=auth_headers)
    version = get.json()["data"]["version"]

    resolve = await client.put(
        f"/api/v1/tickets/{ticket_id}",
        json={"status": "Resolved", "expected_version": version},
        headers=auth_headers,
    )
    assert resolve.status_code == 200
    resolved = resolve.json()["data"]
    assert resolved["status"] == "Resolved"
    assert resolved["resolution_time_minutes"] is not None
    assert resolved["resolution_time_minutes"] >= 0

    # Soft delete
    assert (await client.delete(f"/api/v1/tickets/{ticket_id}", headers=auth_headers)).status_code == 204


@pytest.mark.asyncio
async def test_ticket_list_filtered_by_status(client: AsyncClient, auth_headers):
    await client.post(
        "/api/v1/tickets/",
        json={"subject": "Status Filter Test", "description": "desc", "priority": "Low"},
        headers=auth_headers,
    )
    resp = await client.get("/api/v1/tickets/?status=Open", headers=auth_headers)
    assert resp.status_code == 200
    for t in resp.json()["data"]:
        assert t["status"] == "Open"


@pytest.mark.asyncio
async def test_ticket_not_found_returns_404(client: AsyncClient, auth_headers):
    resp = await client.get(f"/api/v1/tickets/{uuid.uuid4()}", headers=auth_headers)
    assert resp.status_code == 404


# ── ACTIVITIES / TIMELINE ─────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_activity_logged_for_lead(client: AsyncClient, auth_headers):
    lead = (await client.post(
        "/api/v1/leads/",
        json={"first_name": "Activity", "last_name": "Test"},
        headers=auth_headers,
    )).json()["data"]

    resp = await client.post(
        "/api/v1/activities/",
        json={
            "type": "Call",
            "description": "Called the prospect",
            "related_to_type": "Lead",
            "related_to_id": lead["id"],
        },
        headers=auth_headers,
    )
    assert resp.status_code == 201
    act = resp.json()["data"]
    assert act["type"] == "Call"
    assert act["related_to_type"] == "Lead"


@pytest.mark.asyncio
async def test_activity_invalid_type_returns_422(client: AsyncClient, auth_headers):
    lead = (await client.post(
        "/api/v1/leads/",
        json={"first_name": "Act", "last_name": "Invalid"},
        headers=auth_headers,
    )).json()["data"]

    resp = await client.post(
        "/api/v1/activities/",
        json={
            "type": "InvalidType",
            "description": "test",
            "related_to_type": "Lead",
            "related_to_id": lead["id"],
        },
        headers=auth_headers,
    )
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_activity_list_paginated(client: AsyncClient, auth_headers):
    resp = await client.get("/api/v1/activities/?skip=0&limit=5", headers=auth_headers)
    assert resp.status_code == 200
    body = resp.json()
    assert body["success"] is True
    assert "meta" in body


# ── NOTIFICATIONS ─────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_notification_mark_read(client: AsyncClient, auth_headers, db, test_tenant, test_user):
    from app.services.notification_service import create_notification

    notif = await create_notification(
        db, tenant_id=test_tenant.id, user_id=test_user.id,
        type="task_assigned", message="New task for you",
        action_url="/tasks/1", created_by=test_user.id,
    )

    resp = await client.put(
        f"/api/v1/notifications/{notif.id}/read",
        headers=auth_headers,
    )
    assert resp.status_code == 200
    assert resp.json()["data"]["is_read"] is True


@pytest.mark.asyncio
async def test_notifications_list_paginated(client: AsyncClient, auth_headers):
    resp = await client.get("/api/v1/notifications/", headers=auth_headers)
    assert resp.status_code == 200
    assert resp.json()["success"] is True
    assert "meta" in resp.json()
