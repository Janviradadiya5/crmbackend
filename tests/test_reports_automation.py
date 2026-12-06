"""
Reports & Automation Engine tests.
Covers: Dashboard KPIs, Sales/Leads/Support/Finance reports,
        Automation rule CRUD, trigger evaluation, history.
"""
import pytest
import uuid
from httpx import AsyncClient


# ── REPORTS ───────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_dashboard_kpis_schema(client: AsyncClient, auth_headers):
    resp = await client.get("/api/v1/reports/dashboard", headers=auth_headers)
    assert resp.status_code == 200
    data = resp.json()["data"]
    for key in ["total_leads", "total_customers", "open_deals",
                "total_revenue", "open_tickets", "upcoming_tasks", "recent_activities"]:
        assert key in data, f"Missing KPI: {key}"


@pytest.mark.asyncio
async def test_sales_report(client: AsyncClient, auth_headers):
    resp = await client.get("/api/v1/reports/sales", headers=auth_headers)
    assert resp.status_code == 200
    assert "trends" in resp.json()["data"]
    assert isinstance(resp.json()["data"]["trends"], list)


@pytest.mark.asyncio
async def test_leads_report(client: AsyncClient, auth_headers):
    resp = await client.get("/api/v1/reports/leads", headers=auth_headers)
    assert resp.status_code == 200
    assert "sources" in resp.json()["data"]


@pytest.mark.asyncio
async def test_support_report(client: AsyncClient, auth_headers):
    resp = await client.get("/api/v1/reports/support", headers=auth_headers)
    assert resp.status_code == 200
    assert "metrics" in resp.json()["data"]


@pytest.mark.asyncio
async def test_finance_report_schema(client: AsyncClient, auth_headers):
    resp = await client.get("/api/v1/reports/finance", headers=auth_headers)
    assert resp.status_code == 200
    data = resp.json()["data"]
    for key in ["total_invoiced", "total_collected", "outstanding_balance",
                "overdue_count", "overdue_amount", "invoice_summary"]:
        assert key in data, f"Missing finance field: {key}"


@pytest.mark.asyncio
async def test_finance_report_with_date_range(client: AsyncClient, auth_headers):
    resp = await client.get(
        "/api/v1/reports/finance",
        params={"start_date": "2026-01-01", "end_date": "2026-12-31"},
        headers=auth_headers,
    )
    assert resp.status_code == 200
    data = resp.json()["data"]
    assert data["start_date"] == "2026-01-01"
    assert data["end_date"] == "2026-12-31"


@pytest.mark.asyncio
async def test_reports_require_auth(client: AsyncClient):
    assert (await client.get("/api/v1/reports/dashboard")).status_code == 401
    assert (await client.get("/api/v1/reports/finance")).status_code == 401


# ── AUTOMATION ENGINE ─────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_automation_rule_crud(client: AsyncClient, auth_headers):
    # Create
    resp = await client.post(
        "/api/v1/automations/",
        json={
            "name": "Auto-assign new leads",
            "trigger_event": "lead_created",
            "conditions": {},
            "actions": [{"type": "notify_manager", "message": "New lead arrived"}],
            "is_active": True,
        },
        headers=auth_headers,
    )
    assert resp.status_code == 201, resp.text
    rule = resp.json()["data"]
    assert rule["trigger_event"] == "lead_created"
    assert rule["is_active"] is True
    assert rule["version"] == 1
    rule_id = rule["id"]

    # Update — toggle off
    upd = await client.put(
        f"/api/v1/automations/{rule_id}",
        json={"is_active": False, "expected_version": rule["version"]},
        headers=auth_headers,
    )
    assert upd.status_code == 200
    assert upd.json()["data"]["is_active"] is False

    # List
    lst = await client.get("/api/v1/automations/", headers=auth_headers)
    assert lst.status_code == 200
    assert isinstance(lst.json()["data"], list)

    # Delete
    del_resp = await client.delete(f"/api/v1/automations/{rule_id}", headers=auth_headers)
    assert del_resp.status_code == 204


@pytest.mark.asyncio
async def test_automation_history_list(client: AsyncClient, auth_headers):
    resp = await client.get("/api/v1/automations/history/", headers=auth_headers)
    assert resp.status_code == 200
    assert isinstance(resp.json()["data"], list)


@pytest.mark.asyncio
async def test_automation_rule_missing_returns_404(client: AsyncClient, auth_headers):
    resp = await client.get(f"/api/v1/automations/{uuid.uuid4()}", headers=auth_headers)
    assert resp.status_code == 404
