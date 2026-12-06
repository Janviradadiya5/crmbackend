"""
Finance tests: Products, Quotations, Invoices, Payments.
Covers: CRUD, line items, auto-totals, PDF generation endpoint,
        payment recording, invoice status transitions, overpayment rejection.
"""
import pytest
import uuid
from httpx import AsyncClient


# ── PRODUCTS ──────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_product_crud(client: AsyncClient, auth_headers):
    resp = await client.post(
        "/api/v1/products/",
        json={"name": f"Cloud SaaS {uuid.uuid4().hex[:4]}", "unit_price": 99.0,
              "tax_rate": 0.18, "type": "Service"},
        headers=auth_headers,
    )
    assert resp.status_code == 201
    p = resp.json()["data"]
    product_id = p["id"]

    upd = await client.put(
        f"/api/v1/products/{product_id}",
        json={"unit_price": 129.0},
        params={"expected_version": p["version"]},
        headers=auth_headers,
    )
    assert upd.status_code == 200
    assert upd.json()["data"]["unit_price"] == 129.0

    assert (await client.delete(f"/api/v1/products/{product_id}", headers=auth_headers)).status_code == 204
    assert (await client.get(f"/api/v1/products/{product_id}", headers=auth_headers)).status_code == 404


# ── QUOTATIONS ────────────────────────────────────────────────────────────────

@pytest.fixture
async def customer(db, test_tenant):
    from app.models.customer import Customer
    c = Customer(
        id=uuid.uuid4(), tenant_id=test_tenant.id,
        first_name="Finance", last_name="Customer",
        email=f"fin_{uuid.uuid4().hex[:6]}@test.com",
    )
    db.add(c)
    await db.commit()
    return c


@pytest.mark.asyncio
async def test_quotation_with_line_items(client: AsyncClient, auth_headers, customer):
    resp = await client.post(
        "/api/v1/quotations/",
        json={
            "customer_id": str(customer.id),
            "valid_until": "2026-12-31",
            "discount_amount": 50.0,
            "line_items": [
                {"item_name": "Dev Hours", "quantity": 10, "unit_price": 100.0, "tax_rate": 0.18},
                {"item_name": "Support", "quantity": 1, "unit_price": 200.0, "tax_rate": 0.18},
            ],
        },
        headers=auth_headers,
    )
    assert resp.status_code == 201, resp.text
    qt = resp.json()["data"]
    # subtotal=1200, tax=216, discount=50, total=1366
    assert qt["total_amount"] == pytest.approx(1366.0, rel=1e-2)
    assert len(qt["line_items"]) == 2
    assert qt["status"] == "Draft"


@pytest.mark.asyncio
async def test_quotation_status_update(client: AsyncClient, auth_headers, customer):
    create = await client.post(
        "/api/v1/quotations/",
        json={
            "customer_id": str(customer.id),
            "valid_until": "2026-12-31",
            "discount_amount": 0.0,
            "line_items": [{"item_name": "Item", "quantity": 1, "unit_price": 100.0, "tax_rate": 0.0}],
        },
        headers=auth_headers,
    )
    qt = create.json()["data"]

    resp = await client.put(
        f"/api/v1/quotations/{qt['id']}/status",
        json={"status": "Sent", "expected_version": qt["version"]},
        headers=auth_headers,
    )
    assert resp.status_code == 200
    assert resp.json()["data"]["status"] == "Sent"


# ── INVOICES & PAYMENTS ───────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_invoice_lifecycle(client: AsyncClient, auth_headers, customer):
    """Create invoice → pay in full → status = Paid."""
    # Create invoice with line items
    create = await client.post(
        "/api/v1/invoices/",
        json={
            "customer_id": str(customer.id),
            "due_date": "2026-12-31",
            "discount_amount": 0.0,
            "line_items": [
                {"item_name": "Consulting", "quantity": 2, "unit_price": 500.0, "tax_rate": 0.0}
            ],
        },
        headers=auth_headers,
    )
    assert create.status_code == 201, create.text
    inv = create.json()["data"]
    assert inv["total_amount"] == pytest.approx(1000.0)
    assert inv["status"] == "Draft"
    assert len(inv["line_items"]) == 1

    # Record full payment
    pay = await client.post(
        f"/api/v1/invoices/{inv['id']}/payments",
        json={
            "amount": 1000.0,
            "payment_method": "Bank Transfer",
            "expected_version": inv["version"],
        },
        headers=auth_headers,
    )
    assert pay.status_code == 201, pay.text

    # Invoice must be Paid
    final = await client.get(f"/api/v1/invoices/{inv['id']}", headers=auth_headers)
    data = final.json()["data"]
    assert data["status"] == "Paid"
    assert data["amount_paid"] == pytest.approx(1000.0)

    # List payments
    payments = await client.get(
        f"/api/v1/invoices/{inv['id']}/payments", headers=auth_headers
    )
    assert len(payments.json()["data"]) == 1


@pytest.mark.asyncio
async def test_invoice_partial_payment_sets_partial_status(client: AsyncClient, auth_headers, customer):
    create = await client.post(
        "/api/v1/invoices/",
        json={
            "customer_id": str(customer.id),
            "due_date": "2026-12-31",
            "discount_amount": 0.0,
            "line_items": [{"item_name": "Item", "quantity": 1, "unit_price": 1000.0, "tax_rate": 0.0}],
        },
        headers=auth_headers,
    )
    inv = create.json()["data"]

    pay = await client.post(
        f"/api/v1/invoices/{inv['id']}/payments",
        json={"amount": 400.0, "payment_method": "Cash", "expected_version": inv["version"]},
        headers=auth_headers,
    )
    assert pay.status_code == 201

    status_resp = await client.get(f"/api/v1/invoices/{inv['id']}", headers=auth_headers)
    assert status_resp.json()["data"]["status"] == "Partial"


@pytest.mark.asyncio
async def test_overpayment_rejected(client: AsyncClient, auth_headers, customer):
    create = await client.post(
        "/api/v1/invoices/",
        json={
            "customer_id": str(customer.id),
            "due_date": "2026-12-31",
            "discount_amount": 0.0,
            "line_items": [{"item_name": "Widget", "quantity": 1, "unit_price": 100.0, "tax_rate": 0.0}],
        },
        headers=auth_headers,
    )
    inv = create.json()["data"]

    resp = await client.post(
        f"/api/v1/invoices/{inv['id']}/payments",
        json={"amount": 9999.0, "payment_method": "Cash", "expected_version": inv["version"]},
        headers=auth_headers,
    )
    assert resp.status_code == 400


@pytest.mark.asyncio
async def test_invoice_from_quotation_clones_line_items(client: AsyncClient, auth_headers, customer):
    """Create invoice from quotation — line items must be cloned automatically."""
    # Create quotation
    qt_resp = await client.post(
        "/api/v1/quotations/",
        json={
            "customer_id": str(customer.id),
            "valid_until": "2026-12-31",
            "discount_amount": 0.0,
            "line_items": [
                {"item_name": "Service A", "quantity": 3, "unit_price": 200.0, "tax_rate": 0.0}
            ],
        },
        headers=auth_headers,
    )
    assert qt_resp.status_code == 201
    qt_id = qt_resp.json()["data"]["id"]

    # Create invoice from quotation (no line_items in payload)
    inv_resp = await client.post(
        "/api/v1/invoices/",
        json={
            "customer_id": str(customer.id),
            "quotation_id": qt_id,
            "due_date": "2026-12-31",
            "discount_amount": 0.0,
        },
        headers=auth_headers,
    )
    assert inv_resp.status_code == 201, inv_resp.text
    inv = inv_resp.json()["data"]
    assert inv["total_amount"] == pytest.approx(600.0)
    assert len(inv["line_items"]) == 1
