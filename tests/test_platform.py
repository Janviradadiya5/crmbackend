"""
Platform feature tests: Imports/Exports, Attachments, Email Templates, Invitations.
Covers: CSV export, bulk actions, import job creation, presigned upload URL,
        attachment metadata, email templates CRUD, invitation flow.
"""
import pytest
import uuid
from unittest.mock import patch, AsyncMock, MagicMock
from httpx import AsyncClient


# ── IMPORTS / EXPORTS ─────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_create_import_job(client: AsyncClient, auth_headers):
    with patch("app.tasks.imports.process_import_task") as mock_task:
        mock_task.kiq = AsyncMock(return_value=None)
        resp = await client.post(
            "/api/v1/imports/job",
            json={
                "module": "leads",
                "file_name": "leads.csv",
                "storage_path": f"crm-uploads/{uuid.uuid4()}/leads.csv",
                "field_mapping": {"first_name": "First Name"},
                "duplicate_strategy": "skip",
            },
            headers=auth_headers,
        )
    assert resp.status_code == 201, resp.text
    data = resp.json()["data"]
    assert data["module"] == "leads"
    assert data["status"] in ["Pending", "Processing"]


@pytest.mark.asyncio
async def test_get_import_job_by_id(client: AsyncClient, auth_headers):
    with patch("app.tasks.imports.process_import_task") as mock_task:
        mock_task.kiq = AsyncMock(return_value=None)
        create = await client.post(
            "/api/v1/imports/job",
            json={
                "module": "customers",
                "file_name": "customers.csv",
                "storage_path": f"crm-uploads/{uuid.uuid4()}/customers.csv",
                "field_mapping": {},
                "duplicate_strategy": "skip",
            },
            headers=auth_headers,
        )
    job_id = create.json()["data"]["id"]

    get = await client.get(f"/api/v1/imports/job/{job_id}", headers=auth_headers)
    assert get.status_code == 200
    assert get.json()["data"]["id"] == job_id


@pytest.mark.asyncio
async def test_import_job_not_found_returns_404(client: AsyncClient, auth_headers):
    resp = await client.get(f"/api/v1/imports/job/{uuid.uuid4()}", headers=auth_headers)
    assert resp.status_code == 404


@pytest.mark.asyncio
async def test_export_leads_returns_csv(client: AsyncClient, auth_headers):
    resp = await client.get("/api/v1/imports/export/leads", headers=auth_headers)
    assert resp.status_code == 200
    assert "text/csv" in resp.headers.get("content-type", "")


@pytest.mark.asyncio
async def test_export_unsupported_module_returns_400(client: AsyncClient, auth_headers):
    resp = await client.get("/api/v1/imports/export/unicorn_module", headers=auth_headers)
    assert resp.status_code == 400


@pytest.mark.asyncio
async def test_bulk_delete_leads(client: AsyncClient, auth_headers):
    ids = []
    for i in range(3):
        r = await client.post(
            "/api/v1/leads/",
            json={"first_name": f"Bulk{i}", "last_name": "Del"},
            headers=auth_headers,
        )
        ids.append(r.json()["data"]["id"])

    resp = await client.post(
        "/api/v1/imports/bulk-actions/leads",
        json={"action": "delete", "ids": ids},
        headers=auth_headers,
    )
    assert resp.status_code == 200
    assert resp.json()["data"]["affected_rows"] == 3


# ── ATTACHMENTS ───────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_presigned_upload_url_generated(client: AsyncClient, auth_headers):
    fake_url = "http://minio:9000/attachments/tenant/file.pdf?sig=fake"
    with patch("minio.Minio") as mock_cls:
        mock_minio = MagicMock()
        mock_minio.bucket_exists.return_value = True
        mock_minio.presigned_put_object.return_value = fake_url
        mock_cls.return_value = mock_minio

        resp = await client.post(
            "/api/v1/attachments/presigned-upload",
            params={"filename": "contract.pdf", "content_type": "application/pdf"},
            headers=auth_headers,
        )
    assert resp.status_code == 200
    assert "upload_url" in resp.json()["data"]
    assert "object_name" in resp.json()["data"]


@pytest.mark.asyncio
async def test_create_attachment_metadata(client: AsyncClient, auth_headers, db, test_tenant):
    from app.models.lead import Lead
    lead = Lead(
        id=uuid.uuid4(), tenant_id=test_tenant.id,
        first_name="Attach", last_name="Lead",
        status="New", created_by=test_tenant.id,
    )
    db.add(lead)
    await db.commit()

    resp = await client.post(
        "/api/v1/attachments/",
        json={
            "file_name": "proposal.pdf",
            "mime_type": "application/pdf",
            "storage_path": f"attachments/{uuid.uuid4()}/proposal.pdf",
            "file_size": 102400,
            "related_to_type": "Lead",
            "related_to_id": str(lead.id),
        },
        headers=auth_headers,
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["data"]["file_name"] == "proposal.pdf"


# ── EMAIL TEMPLATES ───────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_email_template_crud(client: AsyncClient, auth_headers):
    # Create
    resp = await client.post(
        "/api/v1/emails/templates",
        json={
            "name": f"Welcome {uuid.uuid4().hex[:4]}",
            "subject": "Welcome!",
            "body_html": "<h1>Welcome!</h1>",
        },
        headers=auth_headers,
    )
    assert resp.status_code == 201
    tpl = resp.json()["data"]
    tpl_id = tpl["id"]

    # Get by ID
    get = await client.get(f"/api/v1/emails/templates/{tpl_id}", headers=auth_headers)
    assert get.status_code == 200
    assert get.json()["data"]["id"] == tpl_id

    # Update
    upd = await client.put(
        f"/api/v1/emails/templates/{tpl_id}",
        json={"subject": "Updated Subject"},
        params={"expected_version": tpl["version"]},
        headers=auth_headers,
    )
    assert upd.status_code == 200
    assert upd.json()["data"]["subject"] == "Updated Subject"

    # Delete
    assert (await client.delete(
        f"/api/v1/emails/templates/{tpl_id}", headers=auth_headers
    )).status_code == 200

    assert (await client.get(
        f"/api/v1/emails/templates/{tpl_id}", headers=auth_headers
    )).status_code == 404


# ── INVITATIONS ───────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_invitation_flow(client: AsyncClient, auth_headers, test_role):
    """Create invitation — email is mocked globally in conftest."""
    resp = await client.post(
        "/api/v1/invitations/",
        json={
            "email": f"invite_{uuid.uuid4().hex[:6]}@testcorp.com",
            "role_id": str(test_role.id),
        },
        headers=auth_headers,
    )
    assert resp.status_code == 201, resp.text
    invite = resp.json()["data"]
    assert invite["status"] == "pending"
    assert "token" in invite


@pytest.mark.asyncio
async def test_list_invitations(client: AsyncClient, auth_headers):
    resp = await client.get("/api/v1/invitations/", headers=auth_headers)
    assert resp.status_code == 200
    assert isinstance(resp.json()["data"], list)
