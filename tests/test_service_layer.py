"""
Service-layer unit tests — business rules, PDF generation, automation task.
Tests service functions directly, bypassing the HTTP layer.
"""
import pytest
import uuid
import datetime
from unittest.mock import patch, AsyncMock, MagicMock
from app.services.pdf_service import build_invoice_html, build_quotation_html, generate_pdf_from_html


# ── Lead service business rules ───────────────────────────────────────────────

@pytest.mark.asyncio
async def test_lead_status_update_increments_version(db, test_tenant, test_user):
    from app.services import lead_service
    from app.schemas.lead import LeadCreate, LeadUpdate

    lead = await lead_service.create_lead(
        db,
        data=LeadCreate(first_name="John", last_name="Doe", status="New"),
        tenant_id=test_tenant.id,
        created_by=test_user.id,
    )
    assert lead.version == 1

    updated = await lead_service.update_lead(
        db,
        lead_id=lead.id,
        tenant_id=test_tenant.id,
        data=LeadUpdate(status="Qualified"),
        updated_by=test_user.id,
        expected_version=lead.version,
    )
    assert updated.status == "Qualified"
    assert updated.version == 2


# ── PDF service ───────────────────────────────────────────────────────────────

def test_invoice_html_contains_number_and_balance():
    html = build_invoice_html(
        invoice_number="INV-001", status="Sent", due_date="2026-12-31",
        rows="", subtotal=1000.0, discount_amount=0.0, tax_amount=0.0,
        total_amount=1000.0, amount_paid=400.0,
    )
    assert "INV-001" in html
    assert "600.0" in html   # balance_due
    assert "Balance Due" in html
    assert "<!DOCTYPE html>" in html


def test_quotation_html_contains_number():
    html = build_quotation_html(
        quote_number="QT-001", status="Draft", valid_until="2026-09-30",
        rows="", subtotal=500.0, discount_amount=0.0, tax_amount=0.0, total_amount=500.0,
    )
    assert "QT-001" in html
    assert "2026-09-30" in html


def test_invoice_html_none_due_date_shows_na():
    html = build_invoice_html(
        invoice_number="INV-X", status="Draft", due_date=None,
        rows="", subtotal=0.0, discount_amount=0.0, tax_amount=0.0,
        total_amount=0.0, amount_paid=0.0,
    )
    assert "N/A" in html


@pytest.mark.asyncio
async def test_pdf_generation_calls_gotenberg_and_minio():
    fake_pdf = b"%PDF-1.4 fake"
    fake_url = "http://localhost:9000/invoices/test.pdf?X-Amz-Signature=abc"
    tenant_id = uuid.uuid4()

    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.content = fake_pdf

    # Internal client: bucket_exists + put_object
    mock_internal = MagicMock()
    mock_internal.bucket_exists.return_value = True
    mock_internal.put_object.return_value = None

    # Presign client: produces the browser-accessible URL
    mock_presign = MagicMock()
    mock_presign.presigned_get_object.return_value = fake_url

    with patch("httpx.AsyncClient") as mock_cls, \
         patch("app.core.minio_client.get_minio_internal", return_value=mock_internal), \
         patch("app.core.minio_client.get_minio_presign", return_value=mock_presign):
        mock_http = AsyncMock()
        mock_http.__aenter__ = AsyncMock(return_value=mock_http)
        mock_http.__aexit__ = AsyncMock(return_value=False)
        mock_http.post = AsyncMock(return_value=mock_response)
        mock_cls.return_value = mock_http

        result = await generate_pdf_from_html(
            html="<html><body>Test</body></html>",
            bucket="invoices",
            object_name=f"{tenant_id}/INV-TEST.pdf",
            tenant_id=tenant_id,
        )

    assert result == fake_url
    mock_http.post.assert_called_once()
    assert "chromium/convert/html" in mock_http.post.call_args[0][0]
    mock_internal.put_object.assert_called_once()
    mock_presign.presigned_get_object.assert_called_once()

    call = mock_presign.presigned_get_object.call_args
    expires = (call.kwargs or {}).get("expires") or (call.args[2] if len(call.args) > 2 else None)
    assert isinstance(expires, datetime.timedelta)


@pytest.mark.asyncio
async def test_pdf_raises_502_on_gotenberg_failure():
    from fastapi import HTTPException

    mock_response = MagicMock()
    mock_response.status_code = 500
    mock_response.content = b"error"

    with patch("httpx.AsyncClient") as mock_cls:
        mock_http = AsyncMock()
        mock_http.__aenter__ = AsyncMock(return_value=mock_http)
        mock_http.__aexit__ = AsyncMock(return_value=False)
        mock_http.post = AsyncMock(return_value=mock_response)
        mock_cls.return_value = mock_http

        with pytest.raises(HTTPException) as exc:
            await generate_pdf_from_html(
                html="<html></html>", bucket="invoices",
                object_name="test.pdf", tenant_id=uuid.uuid4(),
            )
    assert exc.value.status_code == 502


# ── Automation task ───────────────────────────────────────────────────────────

def _mock_session(rule):
    result = MagicMock()
    result.scalar_one_or_none.return_value = rule
    session = AsyncMock()
    session.execute = AsyncMock(return_value=result)
    ctx = MagicMock()
    ctx.__aenter__ = AsyncMock(return_value=session)
    ctx.__aexit__ = AsyncMock(return_value=False)
    return ctx


@pytest.mark.asyncio
async def test_automation_dispatches_correct_action():
    from app.tasks.automations import execute_automation_task

    rid = str(uuid.uuid4())
    tid = str(uuid.uuid4())
    rule = MagicMock()
    rule.id = uuid.UUID(rid)
    rule.tenant_id = uuid.UUID(tid)
    rule.trigger_event = "lead_created"
    rule.is_active = True
    rule.is_deleted = False
    rule.conditions = {}
    rule.actions = [{"type": "notify_manager", "message": "New lead", "manager_id": str(uuid.uuid4())}]

    with patch("app.tasks.automations.AsyncSessionLocal", return_value=_mock_session(rule)), \
         patch("app.tasks.automations._dispatch_notify_manager", new_callable=AsyncMock) as mock_notify, \
         patch("app.services.automation_history_service.history_repo.create",
               new_callable=AsyncMock, return_value=MagicMock(id=uuid.uuid4())), \
         patch("app.services.automation_history_service.history_repo.update",
               new_callable=AsyncMock, return_value=MagicMock(id=uuid.uuid4())):
        await execute_automation_task(rid, {"entity_id": str(uuid.uuid4())}, tid)

    mock_notify.assert_called_once()
    assert mock_notify.call_args[0][0]["type"] == "notify_manager"


@pytest.mark.asyncio
async def test_automation_skips_when_condition_not_met():
    from app.tasks.automations import execute_automation_task

    rid = str(uuid.uuid4())
    tid = str(uuid.uuid4())
    rule = MagicMock()
    rule.id = uuid.UUID(rid)
    rule.tenant_id = uuid.UUID(tid)
    rule.trigger_event = "deal_updated"
    rule.is_active = True
    rule.is_deleted = False
    rule.conditions = {"stage": "Won"}
    rule.actions = [{"type": "notify_manager"}]

    with patch("app.tasks.automations.AsyncSessionLocal", return_value=_mock_session(rule)), \
         patch("app.tasks.automations._dispatch_notify_manager", new_callable=AsyncMock) as mock_notify, \
         patch("app.services.automation_history_service.history_repo.create",
               new_callable=AsyncMock, return_value=MagicMock(id=uuid.uuid4())), \
         patch("app.services.automation_history_service.history_repo.update",
               new_callable=AsyncMock, return_value=MagicMock(id=uuid.uuid4())):
        await execute_automation_task(rid, {"stage": "New"}, tid)  # condition not met

    mock_notify.assert_not_called()
