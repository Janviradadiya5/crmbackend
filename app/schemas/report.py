from pydantic import BaseModel, ConfigDict
from datetime import datetime, date
from typing import List, Optional
import uuid


class DashboardKPIsResponse(BaseModel):
    tenant_id: uuid.UUID
    total_leads: int
    total_customers: int
    total_companies: int
    open_deals: int
    total_revenue: float
    open_tickets: int
    upcoming_tasks: int
    recent_activities: List[dict]

    model_config = ConfigDict(from_attributes=True)


class SalesTrendItem(BaseModel):
    month: str  # Format: YYYY-MM
    revenue: float
    closed_deals: int


class SalesReportsResponse(BaseModel):
    tenant_id: uuid.UUID
    trends: List[SalesTrendItem]


class LeadSourceItem(BaseModel):
    source: str
    count: int
    conversion_rate: float


class LeadReportsResponse(BaseModel):
    tenant_id: uuid.UUID
    sources: List[LeadSourceItem]


class SupportMetricItem(BaseModel):
    status: str
    count: int
    avg_resolution_time_minutes: float | None


class SupportReportsResponse(BaseModel):
    tenant_id: uuid.UUID
    metrics: List[SupportMetricItem]


class InvoiceStatusSummaryItem(BaseModel):
    status: str
    count: int
    total_amount: float


class FinanceReportsResponse(BaseModel):
    tenant_id: uuid.UUID
    start_date: date | None
    end_date: date | None
    total_invoiced: float          # Sum of all invoice total_amounts
    total_collected: float         # Sum of all payments (amount_paid)
    outstanding_balance: float     # total_invoiced - total_collected
    overdue_count: int             # Number of overdue invoices
    overdue_amount: float          # Total value of overdue invoices
    invoice_summary: List[InvoiceStatusSummaryItem]  # Breakdown by status

    model_config = ConfigDict(from_attributes=True)
