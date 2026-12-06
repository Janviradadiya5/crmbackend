import logging
import uuid
import asyncio
from typing import List, Dict, Any
from sqlalchemy import select, or_, String, cast
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.lead import Lead
from app.models.customer import Customer
from app.models.deal import Deal
from app.models.invoice import Invoice
from app.models.ticket import Ticket
from app.schemas.search import SearchResultItem, GlobalSearchResponse

logger = logging.getLogger(__name__)

async def _search_leads(db: AsyncSession, tenant_id: uuid.UUID, query: str, user_permissions: List[str]) -> List[SearchResultItem]:
    if "leads:read" not in user_permissions:
        return []
    
    stmt = select(Lead).where(
        Lead.tenant_id == tenant_id,
        Lead.is_deleted == False,
        or_(
            Lead.first_name.ilike(f"%{query}%"),
            Lead.last_name.ilike(f"%{query}%"),
            Lead.email.ilike(f"%{query}%"),
            Lead.company_name.ilike(f"%{query}%")
        )
    ).limit(10)
    
    result = await db.execute(stmt)
    leads = result.scalars().all()
    
    return [
        SearchResultItem(
            id=lead.id,
            type="lead",
            title=f"{lead.first_name} {lead.last_name}",
            subtitle=lead.email,
            status=lead.status,
            created_at=lead.created_at,
            url_path=f"/leads/{lead.id}"
        )
        for lead in leads
    ]

async def _search_customers(db: AsyncSession, tenant_id: uuid.UUID, query: str, user_permissions: List[str]) -> List[SearchResultItem]:
    if "customers:read" not in user_permissions:
        return []
    
    stmt = select(Customer).where(
        Customer.tenant_id == tenant_id,
        Customer.is_deleted == False,
        or_(
            Customer.first_name.ilike(f"%{query}%"),
            Customer.last_name.ilike(f"%{query}%"),
            Customer.email.ilike(f"%{query}%")
        )
    ).limit(10)
    
    result = await db.execute(stmt)
    customers = result.scalars().all()
    
    return [
        SearchResultItem(
            id=customer.id,
            type="customer",
            title=f"{customer.first_name} {customer.last_name}",
            subtitle=customer.email,
            status=customer.status,
            created_at=customer.created_at,
            url_path=f"/customers/{customer.id}"
        )
        for customer in customers
    ]

async def _search_deals(db: AsyncSession, tenant_id: uuid.UUID, query: str, user_permissions: List[str]) -> List[SearchResultItem]:
    if "deals:read" not in user_permissions:
        return []
    
    stmt = select(Deal).where(
        Deal.tenant_id == tenant_id,
        Deal.is_deleted == False,
        Deal.name.ilike(f"%{query}%")
    ).limit(10)
    
    result = await db.execute(stmt)
    deals = result.scalars().all()
    
    return [
        SearchResultItem(
            id=deal.id,
            type="deal",
            title=deal.name,
            subtitle=f"${deal.amount:,.2f}",
            status=deal.stage,
            created_at=deal.created_at,
            url_path=f"/deals/{deal.id}"
        )
        for deal in deals
    ]

async def _search_invoices(db: AsyncSession, tenant_id: uuid.UUID, query: str, user_permissions: List[str]) -> List[SearchResultItem]:
    if "invoices:read" not in user_permissions:
        return []
    
    stmt = select(Invoice).where(
        Invoice.tenant_id == tenant_id,
        Invoice.is_deleted == False,
        Invoice.invoice_number.ilike(f"%{query}%")
    ).limit(10)
    
    result = await db.execute(stmt)
    invoices = result.scalars().all()
    
    return [
        SearchResultItem(
            id=invoice.id,
            type="invoice",
            title=invoice.invoice_number,
            subtitle=f"${invoice.total_amount:,.2f}",
            status=invoice.status,
            created_at=invoice.created_at,
            url_path=f"/invoices/{invoice.id}"
        )
        for invoice in invoices
    ]

async def _search_tickets(db: AsyncSession, tenant_id: uuid.UUID, query: str, user_permissions: List[str]) -> List[SearchResultItem]:
    if "tickets:read" not in user_permissions:
        return []
    
    stmt = select(Ticket).where(
        Ticket.tenant_id == tenant_id,
        Ticket.is_deleted == False,
        or_(
            Ticket.ticket_number.ilike(f"%{query}%"),
            Ticket.subject.ilike(f"%{query}%")
        )
    ).limit(10)
    
    result = await db.execute(stmt)
    tickets = result.scalars().all()
    
    return [
        SearchResultItem(
            id=ticket.id,
            type="ticket",
            title=ticket.subject,
            subtitle=ticket.ticket_number,
            status=ticket.status,
            created_at=ticket.created_at,
            url_path=f"/tickets/{ticket.id}"
        )
        for ticket in tickets
    ]

async def global_search(db: AsyncSession, tenant_id: uuid.UUID, query: str, user_permissions: List[str]) -> GlobalSearchResponse:
    """
    Perform a concurrent search across multiple entities, enforcing tenant isolation and RBAC.
    Returns per-entity buckets AND a flat combined list.
    """
    # Run all search queries concurrently
    lead_results, customer_results, deal_results, invoice_results, ticket_results = await asyncio.gather(
        _search_leads(db, tenant_id, query, user_permissions),
        _search_customers(db, tenant_id, query, user_permissions),
        _search_deals(db, tenant_id, query, user_permissions),
        _search_invoices(db, tenant_id, query, user_permissions),
        _search_tickets(db, tenant_id, query, user_permissions),
    )

    # Flat combined list sorted by newest first
    all_results = lead_results + customer_results + deal_results + invoice_results + ticket_results
    all_results.sort(key=lambda x: x.created_at, reverse=True)

    return GlobalSearchResponse(
        query=query,
        total_results=len(all_results),
        leads=lead_results,
        customers=customer_results,
        deals=deal_results,
        invoices=invoice_results,
        tickets=ticket_results,
        results=all_results,
    )
