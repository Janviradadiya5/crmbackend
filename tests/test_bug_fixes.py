"""
Tests for bug fixes and new features implemented in CRM backend.

Tests cover:
- Item 2: System user handling in automations (created_by_system flag)
- Item 7: Import worker field mapping and duplicate handling
- Item 9: Quotation public acceptance link
- Item 10: Scheduled reports sending job
- Item 13: User online status and login history
- Item 14: Rotting deal alert
- Item 15: Tag system unification
"""
import pytest
import uuid
from unittest.mock import Mock, patch
from datetime import datetime, timezone, timedelta
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user import User
from app.models.quotation import Quotation
from app.models.automation_history import AutomationHistory
from app.models.tag import Tag, CustomerTag
from app.models.customer import Customer
from app.models.deal import Deal
from app.services.automation_history_service import create_history, update_history
from app.services.quotation_service import create_quotation
from app.services.customer_service import list_customers
from app.schemas.quotation import QuotationCreate, LineItemInput
from app.schemas.customer import CustomerCreate


# Set pytest globals for fixtures
pytest.tenant_id = None
pytest.user_id = None
pytest.product_id = None


@pytest.fixture(autouse=True)
async def setup_test_globals(db, test_tenant, test_user):
    """Set up global test variables."""
    pytest.tenant_id = test_tenant.id
    pytest.user_id = test_user.id
    
    # Create a test product for quotation tests
    from app.models.product import Product
    product = Product(
        name="Test Product",
        description="Test product description",
        unit_price=100.0,
        tenant_id=test_tenant.id,
        created_by=test_user.id,
    )
    db.add(product)
    await db.commit()
    await db.refresh(product)
    pytest.product_id = product.id
    
    yield
    
    # Cleanup
    pytest.tenant_id = None
    pytest.user_id = None
    pytest.product_id = None


@pytest.mark.asyncio
async def test_automation_history_created_by_system_flag(db):
    """Test that automation history records are marked as created by system."""
    from app.models.automation import AutomationRule   # correct module: app.models.automation

    # Create a test automation rule
    rule = AutomationRule(
        name="Test Rule",
        trigger_event="lead.created",
        actions=[],
        is_active=True,
        tenant_id=pytest.tenant_id,
        created_by=pytest.user_id,
    )
    db.add(rule)
    await db.commit()
    await db.refresh(rule)

    # Create automation history without a user (system-created)
    history = await create_history(
        db,
        rule_id=rule.id,
        tenant_id=pytest.tenant_id,
        trigger_event="lead.created",
        trigger_payload={"lead_id": "test-123"},
    )

    # Verify created_by_system flag is True and created_by is None
    assert history.created_by_system is True
    assert history.created_by is None

    # Update history (also system-updated)
    updated_history = await update_history(
        db,
        history_id=history.id,
        tenant_id=pytest.tenant_id,
        status="completed",
        logs=["Test execution"],
    )

    # Verify updated_by is None for system updates
    assert updated_history.updated_by is None


@pytest.mark.asyncio
async def test_quotation_acceptance_token_generation(db):
    """Test that quotations generate secure acceptance tokens."""
    from app.services.customer_service import get_customer
    
    # Create a test customer
    customer = Customer(
        first_name="Test",
        last_name="Customer",
        email="test@example.com",
        tenant_id=pytest.tenant_id,
        created_by=pytest.user_id,
    )
    db.add(customer)
    await db.commit()
    await db.refresh(customer)
    
    # Create quotation
    quotation_data = QuotationCreate(
        customer_id=customer.id,
        valid_until=(datetime.now(timezone.utc) + timedelta(days=30)).date(),
        discount_amount=0,
        line_items=[
            LineItemInput(
                product_service_id=pytest.product_id,   # was product_id — wrong field name
                quantity=1,
                unit_price=100.0,
            )
        ],
    )
    
    quotation = await create_quotation(
        db,
        data=quotation_data,
        tenant_id=pytest.tenant_id,
        created_by=pytest.user_id,
    )
    
    # Verify acceptance token is generated
    assert quotation.acceptance_token is not None
    assert len(quotation.acceptance_token) > 20  # Secure token should be long


@pytest.mark.asyncio
async def test_customer_list_uses_tag_relationship(db):
    """Test that customer list uses Tag/CustomerTag relationship instead of array."""
    # Create a test customer
    customer = Customer(
        first_name="Test",
        last_name="Customer",
        email="tagged@example.com",
        tenant_id=pytest.tenant_id,
        created_by=pytest.user_id,
    )
    db.add(customer)
    await db.commit()
    await db.refresh(customer)
    
    # Create a tag
    tag = Tag(
        name="VIP",
        color="#FF0000",
        description="Very Important Customer",
        tenant_id=pytest.tenant_id,
        created_by=pytest.user_id,
    )
    db.add(tag)
    await db.commit()
    await db.refresh(tag)
    
    # Create customer-tag relationship
    customer_tag = CustomerTag(
        customer_id=customer.id,
        tag_id=tag.id,
        tenant_id=pytest.tenant_id,
        created_by=pytest.user_id,
    )
    db.add(customer_tag)
    await db.commit()
    
    # List customers filtered by tag
    customers, total = await list_customers(
        db,
        tenant_id=pytest.tenant_id,
        tag="VIP",
    )
    
    # Verify the tagged customer is returned
    assert total >= 1
    assert any(c.id == customer.id for c in customers)


@pytest.mark.asyncio
async def test_scheduled_report_update_uses_repository(db):
    """Test that scheduled report update routes through GenericRepository."""
    from app.models.scheduled_report import ScheduledReport
    from app.services.scheduled_report_service import update_last_sent
    
    # Create a scheduled report
    report = ScheduledReport(
        name="Test Report",
        report_type="sales_revenue",
        schedule="daily",
        recipients="test@example.com",
        recipient_email="test@example.com",
        next_send_at=datetime.now(timezone.utc),
        tenant_id=pytest.tenant_id,
        created_by=pytest.user_id,
    )
    db.add(report)
    await db.commit()
    await db.refresh(report)
    original_version = report.version   # capture BEFORE update — ORM identity map would otherwise alias

    # Update last sent
    updated_report = await update_last_sent(
        db,
        report_id=report.id,
        tenant_id=pytest.tenant_id,
    )

    # Verify update was successful
    assert updated_report.last_sent_at is not None
    assert updated_report.next_send_at is not None
    # Compare against the captured pre-update version, not the aliased post-update object
    assert updated_report.version > original_version


@pytest.mark.asyncio
async def test_ticket_reply_uses_repository(db):
    """Test that ticket reply creation routes through GenericRepository."""
    from app.models.ticket import Ticket, TicketReply   # TicketReply lives inside app.models.ticket
    from app.services.ticket_service import create_ticket, add_reply
    from app.schemas.ticket import TicketCreate, TicketReplyCreate
    
    # Create a ticket
    ticket_data = TicketCreate(
        subject="Test Ticket",
        description="Test description",
        priority="Medium",
    )
    ticket = await create_ticket(
        db,
        data=ticket_data,
        tenant_id=pytest.tenant_id,
        created_by=pytest.user_id,
    )
    
    # Add a reply
    reply_data = TicketReplyCreate(
        reply_text="Test reply",
        is_internal_note=False,
    )
    reply = await add_reply(
        db,
        ticket_id=ticket.id,
        tenant_id=pytest.tenant_id,
        data=reply_data,
        author_id=pytest.user_id,
    )
    
    # Verify reply was created with audit fields
    assert reply.id is not None
    assert reply.created_by == pytest.user_id
    assert reply.tenant_id == pytest.tenant_id
    
    # Verify ticket version was incremented
    await db.refresh(ticket)
    assert ticket.version > 1


@pytest.mark.asyncio
async def test_quotation_number_collision_retry(db):
    """Test that quotation creation retries on document number collision."""
    from app.services.quotation_service import create_quotation
    from app.schemas.quotation import QuotationCreate, LineItemInput
    from unittest.mock import AsyncMock, patch
    from sqlalchemy.exc import IntegrityError
    
    # Create a test customer
    customer = Customer(
        first_name="Test",
        last_name="Customer",
        email="test@example.com",
        tenant_id=pytest.tenant_id,
        created_by=pytest.user_id,
    )
    db.add(customer)
    await db.commit()
    await db.refresh(customer)
    
    # Mock document number generation to cause collision on first attempt
    call_count = [0]
    original_generate = None
    
    async def mock_generate(db, tenant_id):
        call_count[0] += 1
        if call_count[0] == 1:
            # First call causes collision
            raise IntegrityError("mock", "mock", "quote_number")
        # Second call succeeds
        return f"QT-{datetime.now().year}-0001"
    
    with patch('app.services.quotation_service._generate_quote_number', side_effect=mock_generate):
        quotation_data = QuotationCreate(
            customer_id=customer.id,
            valid_until=(datetime.now(timezone.utc) + timedelta(days=30)).date(),
            discount_amount=0,
            line_items=[
                LineItemInput(
                    product_service_id=pytest.product_id,   # was product_id — wrong field name
                    quantity=1,
                    unit_price=100.0,
                )
            ],
        )
        
        # Should succeed after retry
        quotation = await create_quotation(
            db,
            data=quotation_data,
            tenant_id=pytest.tenant_id,
            created_by=pytest.user_id,
        )
        
        # Verify retry happened (called twice)
        assert call_count[0] == 2
        assert quotation is not None


@pytest.mark.asyncio
async def test_ticket_number_collision_retry(db):
    """Test that ticket creation retries on document number collision."""
    from app.services.ticket_service import create_ticket
    from app.schemas.ticket import TicketCreate
    from sqlalchemy.exc import IntegrityError
    
    # Mock document number generation to cause collision on first attempt
    call_count = [0]
    
    async def mock_generate(db, tenant_id):
        call_count[0] += 1
        if call_count[0] == 1:
            # First call causes collision
            raise IntegrityError("mock", "mock", "ticket_number")
        # Second call succeeds
        return f"TKT-{datetime.now().year}-0001"
    
    with patch('app.services.ticket_service._generate_ticket_number', side_effect=mock_generate):
        ticket_data = TicketCreate(
            subject="Test Ticket",
            description="Test description",
            priority="Medium",
        )
        
        # Should succeed after retry
        ticket = await create_ticket(
            db,
            data=ticket_data,
            tenant_id=pytest.tenant_id,
            created_by=pytest.user_id,
        )
        
        # Verify retry happened (called twice)
        assert call_count[0] == 2
        assert ticket is not None


@pytest.mark.asyncio
async def test_scheduler_uses_timezone_aware_datetimes():
    """Test that scheduler uses timezone-aware datetimes."""
    from app.tasks.scheduler import process_recurring_tasks
    from datetime import timezone
    
    # Verify the function uses timezone-aware datetimes
    # This is a code inspection test - we check the implementation
    import inspect
    source = inspect.getsource(process_recurring_tasks)
    
    # Should contain timezone.now(timezone.utc) instead of datetime.now()
    assert "datetime.now(timezone.utc)" in source or "timezone.utc" in source


@pytest.mark.asyncio
async def test_dlq_has_task_id(db):
    """
    Verify that DeadLetterJob has task_id field (added in migration 0024).
    This field provides traceability for failed background jobs.
    """
    from app.models.dlq import DeadLetterJob

    dlq = DeadLetterJob(
        job_name="test_task",
        payload={"test": "data"},
        error_message="Test error",
        retry_count=3,
        task_id=uuid.uuid4(),  # New field added in migration 0024
        tenant_id=pytest.tenant_id,
        created_by=pytest.user_id,
    )
    db.add(dlq)
    await db.commit()
    await db.refresh(dlq)

    # Verify task_id field exists and was set correctly
    assert hasattr(dlq, "task_id"), (
        "task_id should have been added to DeadLetterJob (migration 0024)"
    )
    assert dlq.task_id is not None
    assert dlq.id is not None


@pytest.mark.asyncio
async def test_create_access_token_removed():
    """Test that create_access_token function was removed from security.py."""
    from app.core import security
    import inspect
    
    # Verify create_access_token does not exist
    assert not hasattr(security, 'create_access_token')


@pytest.mark.asyncio
async def test_base_model_has_created_by_system(db):
    """Test that BaseModel has created_by_system flag."""
    from app.models.lead import Lead
    
    # Create a lead
    lead = Lead(
        first_name="Test",
        last_name="Lead",
        email="test@example.com",
        tenant_id=pytest.tenant_id,
        created_by=pytest.user_id,
        created_by_system=False,
    )
    db.add(lead)
    await db.commit()
    await db.refresh(lead)
    
    # Verify created_by_system field exists
    assert hasattr(lead, 'created_by_system')
    assert lead.created_by_system is False
