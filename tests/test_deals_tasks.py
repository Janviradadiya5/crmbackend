"""
Deals (Pipeline) + Tasks tests.
Covers: Deal stage progression, lost reason, won/lost, task CRUD,
        subtasks, assignment, optimistic locking.
"""
import pytest
import uuid
from httpx import AsyncClient


# ── DEALS ─────────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_deal_full_crud(client: AsyncClient, auth_headers):
    resp = await client.post(
        "/api/v1/deals/",
        json={"name": "Enterprise Deal", "amount": 50000.0, "stage": "New"},
        headers=auth_headers,
    )
    assert resp.status_code == 201
    deal = resp.json()["data"]
    assert deal["stage"] == "New"
    assert deal["version"] == 1
    deal_id = deal["id"]

    # Update stage
    upd = await client.put(
        f"/api/v1/deals/{deal_id}",
        json={"stage": "Qualified"},
        params={"expected_version": deal["version"]},
        headers=auth_headers,
    )
    assert upd.status_code == 200
    assert upd.json()["data"]["stage"] == "Qualified"

    # Soft delete
    assert (await client.delete(f"/api/v1/deals/{deal_id}", headers=auth_headers)).status_code == 204
    assert (await client.get(f"/api/v1/deals/{deal_id}", headers=auth_headers)).status_code == 404


@pytest.mark.asyncio
async def test_deal_stage_pipeline(client: AsyncClient, auth_headers):
    """Move a deal through all pipeline stages."""
    create = await client.post(
        "/api/v1/deals/",
        json={"name": "Pipeline Deal", "amount": 10000.0, "stage": "New"},
        headers=auth_headers,
    )
    deal_id = create.json()["data"]["id"]

    for stage in ["Contacted", "Qualified", "Proposal", "Negotiation", "Won"]:
        get = await client.get(f"/api/v1/deals/{deal_id}", headers=auth_headers)
        version = get.json()["data"]["version"]

        r = await client.put(
            f"/api/v1/deals/{deal_id}",
            json={"stage": stage},
            params={"expected_version": version},
            headers=auth_headers,
        )
        assert r.status_code == 200, f"Failed at stage {stage}: {r.text}"
        assert r.json()["data"]["stage"] == stage

    # Won deal must have actual_close_date set
    final = await client.get(f"/api/v1/deals/{deal_id}", headers=auth_headers)
    assert final.json()["data"]["actual_close_date"] is not None


@pytest.mark.asyncio
async def test_deal_lost_with_reason(client: AsyncClient, auth_headers):
    create = await client.post(
        "/api/v1/deals/",
        json={"name": "Lost Deal", "amount": 5000.0, "stage": "New"},
        headers=auth_headers,
    )
    deal = create.json()["data"]

    resp = await client.put(
        f"/api/v1/deals/{deal['id']}",
        json={"stage": "Lost", "lost_reason": "Price"},
        params={"expected_version": deal["version"]},
        headers=auth_headers,
    )
    assert resp.status_code == 200
    assert resp.json()["data"]["lost_reason"] == "Price"


@pytest.mark.asyncio
async def test_deal_optimistic_lock_409(client: AsyncClient, auth_headers):
    create = await client.post(
        "/api/v1/deals/",
        json={"name": "Stale Deal", "amount": 1000.0, "stage": "New"},
        headers=auth_headers,
    )
    deal = create.json()["data"]
    old_v = deal["version"]

    await client.put(
        f"/api/v1/deals/{deal['id']}",
        json={"stage": "Contacted"},
        params={"expected_version": old_v},
        headers=auth_headers,
    )
    r2 = await client.put(
        f"/api/v1/deals/{deal['id']}",
        json={"stage": "Qualified"},
        params={"expected_version": old_v},
        headers=auth_headers,
    )
    assert r2.status_code == 409


@pytest.mark.asyncio
async def test_deal_list_pagination(client: AsyncClient, auth_headers):
    resp = await client.get("/api/v1/deals/?skip=0&limit=5", headers=auth_headers)
    assert resp.status_code == 200
    assert resp.json()["meta"]["limit"] == 5


# ── TASKS ─────────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_task_full_crud(client: AsyncClient, auth_headers):
    resp = await client.post(
        "/api/v1/tasks/",
        json={"title": "Follow up call", "priority": "High", "status": "Pending"},
        headers=auth_headers,
    )
    assert resp.status_code == 201
    task = resp.json()["data"]
    task_id = task["id"]
    assert task["status"] == "Pending"

    upd = await client.put(
        f"/api/v1/tasks/{task_id}",
        json={"status": "In Progress"},
        params={"expected_version": task["version"]},
        headers=auth_headers,
    )
    assert upd.status_code == 200
    assert upd.json()["data"]["status"] == "In Progress"

    assert (await client.delete(f"/api/v1/tasks/{task_id}", headers=auth_headers)).status_code == 204
    assert (await client.get(f"/api/v1/tasks/{task_id}", headers=auth_headers)).status_code == 404


@pytest.mark.asyncio
async def test_task_linked_to_lead(client: AsyncClient, auth_headers):
    lead = (await client.post(
        "/api/v1/leads/",
        json={"first_name": "Task", "last_name": "Lead"},
        headers=auth_headers,
    )).json()["data"]

    resp = await client.post(
        "/api/v1/tasks/",
        json={
            "title": "Call the lead",
            "priority": "Medium",
            "status": "Pending",
            "related_to_type": "Lead",
            "related_to_id": lead["id"],
        },
        headers=auth_headers,
    )
    assert resp.status_code == 201
    assert resp.json()["data"]["related_to_type"] == "Lead"


@pytest.mark.asyncio
async def test_task_list_filtered_by_status(client: AsyncClient, auth_headers):
    await client.post(
        "/api/v1/tasks/",
        json={"title": "Pending Task", "priority": "Low", "status": "Pending"},
        headers=auth_headers,
    )
    resp = await client.get("/api/v1/tasks/?status=Pending", headers=auth_headers)
    assert resp.status_code == 200
    for t in resp.json()["data"]:
        assert t["status"] == "Pending"


@pytest.mark.asyncio
async def test_create_subtask(client: AsyncClient, auth_headers):
    parent = (await client.post(
        "/api/v1/tasks/",
        json={"title": "Parent Task", "priority": "Medium", "status": "Pending"},
        headers=auth_headers,
    )).json()["data"]

    resp = await client.post(
        f"/api/v1/tasks/{parent['id']}/subtasks",
        json={"title": "Sub Task", "priority": "Low", "status": "Pending"},
        headers=auth_headers,
    )
    assert resp.status_code == 201
    assert resp.json()["data"]["parent_task_id"] == parent["id"]
