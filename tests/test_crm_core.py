"""
Core CRM tests: Leads, Companies, Customers, Contacts.
Covers: CRUD, soft delete, optimistic locking, convert lead, search,
        company contacts, customer tags.
"""
import pytest
import uuid
from httpx import AsyncClient


# ── LEADS ─────────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_lead_full_crud(client: AsyncClient, auth_headers):
    """Create → Read → Update → Delete lifecycle."""
    # Create
    resp = await client.post(
        "/api/v1/leads/",
        json={"first_name": "Jane", "last_name": "Doe",
              "email": f"jane_{uuid.uuid4().hex[:6]}@test.com",
              "status": "New", "source": "Website"},
        headers=auth_headers,
    )
    assert resp.status_code == 201
    lead = resp.json()["data"]
    assert lead["status"] == "New"
    assert lead["version"] == 1

    lead_id = lead["id"]

    # Read
    get = await client.get(f"/api/v1/leads/{lead_id}", headers=auth_headers)
    assert get.status_code == 200
    assert get.json()["data"]["id"] == lead_id

    # Update
    upd = await client.put(
        f"/api/v1/leads/{lead_id}",
        json={"status": "Contacted"},
        params={"expected_version": 1},
        headers=auth_headers,
    )
    assert upd.status_code == 200
    assert upd.json()["data"]["status"] == "Contacted"
    assert upd.json()["data"]["version"] == 2

    # Soft delete → 204
    del_resp = await client.delete(f"/api/v1/leads/{lead_id}", headers=auth_headers)
    assert del_resp.status_code == 204

    # Must 404 after delete
    assert (await client.get(f"/api/v1/leads/{lead_id}", headers=auth_headers)).status_code == 404


@pytest.mark.asyncio
async def test_lead_list_pagination(client: AsyncClient, auth_headers):
    resp = await client.get("/api/v1/leads/?skip=0&limit=10", headers=auth_headers)
    assert resp.status_code == 200
    body = resp.json()
    assert body["success"] is True
    assert body["meta"]["limit"] == 10
    assert isinstance(body["data"], list)


@pytest.mark.asyncio
async def test_lead_optimistic_lock_409(client: AsyncClient, auth_headers):
    create = await client.post(
        "/api/v1/leads/",
        json={"first_name": "Lock", "last_name": "Test"},
        headers=auth_headers,
    )
    lead = create.json()["data"]
    v = lead["version"]

    # First update succeeds
    await client.put(
        f"/api/v1/leads/{lead['id']}",
        json={"status": "Contacted"},
        params={"expected_version": v},
        headers=auth_headers,
    )
    # Second with same version → 409
    r2 = await client.put(
        f"/api/v1/leads/{lead['id']}",
        json={"status": "Qualified"},
        params={"expected_version": v},
        headers=auth_headers,
    )
    assert r2.status_code == 409


@pytest.mark.asyncio
async def test_convert_lead_to_customer(client: AsyncClient, auth_headers):
    create = await client.post(
        "/api/v1/leads/",
        json={"first_name": "Convert", "last_name": "Me",
              "email": f"conv_{uuid.uuid4().hex[:6]}@test.com"},
        headers=auth_headers,
    )
    lead = create.json()["data"]

    resp = await client.post(
        f"/api/v1/leads/{lead['id']}/convert",
        params={"expected_version": lead["version"]},
        headers=auth_headers,
    )
    assert resp.status_code == 200
    assert "customer_id" in resp.json()["data"]

    # Lead must be Won now
    lead_after = (await client.get(f"/api/v1/leads/{lead['id']}", headers=auth_headers)).json()["data"]
    assert lead_after["status"] == "Won"
    assert lead_after["converted_to_customer_id"] is not None


@pytest.mark.asyncio
async def test_lead_not_found_returns_404(client: AsyncClient, auth_headers):
    resp = await client.get(f"/api/v1/leads/{uuid.uuid4()}", headers=auth_headers)
    assert resp.status_code == 404


@pytest.mark.asyncio
async def test_lead_status_filter(client: AsyncClient, auth_headers):
    await client.post(
        "/api/v1/leads/",
        json={"first_name": "Filter", "last_name": "Lead", "status": "New"},
        headers=auth_headers,
    )
    resp = await client.get("/api/v1/leads/?status=New", headers=auth_headers)
    assert resp.status_code == 200
    for item in resp.json()["data"]:
        assert item["status"] == "New"


# ── COMPANIES ─────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_company_crud(client: AsyncClient, auth_headers):
    # Create
    resp = await client.post(
        "/api/v1/companies/",
        json={"name": f"Acme {uuid.uuid4().hex[:4]}", "industry": "Technology"},
        headers=auth_headers,
    )
    assert resp.status_code == 201
    co = resp.json()["data"]
    co_id = co["id"]

    # Update
    upd = await client.put(
        f"/api/v1/companies/{co_id}",
        json={"website": "https://acme.com"},
        params={"expected_version": co["version"]},
        headers=auth_headers,
    )
    assert upd.status_code == 200
    assert upd.json()["data"]["website"] == "https://acme.com"

    # Delete → 204
    assert (await client.delete(f"/api/v1/companies/{co_id}", headers=auth_headers)).status_code == 204
    assert (await client.get(f"/api/v1/companies/{co_id}", headers=auth_headers)).status_code == 404


@pytest.mark.asyncio
async def test_company_contacts_list(client: AsyncClient, auth_headers):
    """Contacts for a company are listed via the contacts endpoint with company_id filter."""
    create = await client.post(
        "/api/v1/companies/",
        json={"name": "Contact Corp"},
        headers=auth_headers,
    )
    co_id = create.json()["data"]["id"]

    # List contacts for this company via the contacts endpoint
    resp = await client.get(f"/api/v1/contacts/?company_id={co_id}", headers=auth_headers)
    assert resp.status_code == 200
    assert isinstance(resp.json()["data"], list)


# ── CUSTOMERS ─────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_customer_crud(client: AsyncClient, auth_headers):
    resp = await client.post(
        "/api/v1/customers/",
        json={"first_name": "Alice", "last_name": "Smith",
              "email": f"alice_{uuid.uuid4().hex[:6]}@test.com"},
        headers=auth_headers,
    )
    assert resp.status_code == 201
    cust = resp.json()["data"]
    cust_id = cust["id"]

    upd = await client.put(
        f"/api/v1/customers/{cust_id}",
        json={"phone": "+1-555-0001"},
        params={"expected_version": cust["version"]},
        headers=auth_headers,
    )
    assert upd.status_code == 200
    assert upd.json()["data"]["phone"] == "+1-555-0001"

    assert (await client.delete(f"/api/v1/customers/{cust_id}", headers=auth_headers)).status_code == 204
    assert (await client.get(f"/api/v1/customers/{cust_id}", headers=auth_headers)).status_code == 404


# ── GLOBAL SEARCH ─────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_search_returns_entity_buckets(client: AsyncClient, auth_headers):
    # Create a lead so search has something
    await client.post(
        "/api/v1/leads/",
        json={"first_name": "Searchable", "last_name": "Person"},
        headers=auth_headers,
    )
    resp = await client.get("/api/v1/search/?q=Searchable", headers=auth_headers)
    assert resp.status_code == 200
    data = resp.json()["data"]
    for key in ["leads", "customers", "deals", "invoices", "tickets"]:
        assert key in data, f"Missing key: {key}"
    assert any("Searchable" in (r.get("title") or "") for r in data["leads"])


@pytest.mark.asyncio
async def test_search_requires_query_param(client: AsyncClient, auth_headers):
    resp = await client.get("/api/v1/search/", headers=auth_headers)
    assert resp.status_code == 422
