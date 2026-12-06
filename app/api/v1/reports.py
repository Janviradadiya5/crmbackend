from app.core.responses import ok, paginated, ApiResponse, ApiListResponse
from fastapi import APIRouter, Depends, Query, Response
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession
import uuid
from datetime import date
import csv
import io

from app.db.session import get_db
from app.api.dependencies.auth import get_current_tenant_id, RoleChecker
from app.schemas.report import (
    DashboardKPIsResponse, SalesReportsResponse,
    LeadReportsResponse, SupportReportsResponse, FinanceReportsResponse
)
from app.services import report_service

router = APIRouter(prefix="/reports", tags=["Reports & Dashboard"])

_read  = Depends(RoleChecker(["reports:read"]))
_write = Depends(RoleChecker(["reports:write"]))


@router.post("/refresh", status_code=200)
async def refresh_reports(
    db: AsyncSession = Depends(get_db),
    _: None = _write,
):
    """Manually refresh all materialized views."""
    await report_service.refresh_materialized_views(db)
    return ok({"message": "Reports refreshed successfully."})


@router.get("/dashboard", response_model=ApiResponse[DashboardKPIsResponse])
async def get_dashboard_kpis(
    start_date: date | None = Query(None, description="Filter from date (YYYY-MM-DD)"),
    end_date: date | None = Query(None, description="Filter to date (YYYY-MM-DD)"),
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    _: None = _read,
):
    """
    Get high-level dashboard KPIs.
    Optional date-range filtering for leads, customers, deals, revenue, tickets, and tasks.
    """
    data = await report_service.get_dashboard_kpis(
        db, tenant_id=tenant_id, start_date=start_date, end_date=end_date
    )
    return ok(DashboardKPIsResponse.model_validate(data).model_dump())


@router.get("/sales", response_model=ApiResponse[SalesReportsResponse])
async def get_sales_reports(
    start_date: date | None = Query(None, description="Filter from date (YYYY-MM-DD)"),
    end_date: date | None = Query(None, description="Filter to date (YYYY-MM-DD)"),
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    _: None = _read,
):
    """Get sales trends and revenue by month with optional date-range filtering."""
    trends = await report_service.get_sales_trends(
        db, tenant_id=tenant_id, start_date=start_date, end_date=end_date
    )
    return ok(SalesReportsResponse(tenant_id=tenant_id, trends=trends).model_dump())


@router.get("/leads", response_model=ApiResponse[LeadReportsResponse])
async def get_lead_reports(
    start_date: date | None = Query(None, description="Filter from date (YYYY-MM-DD)"),
    end_date: date | None = Query(None, description="Filter to date (YYYY-MM-DD)"),
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    _: None = _read,
):
    """Get lead conversion rates by source with optional date-range filtering."""
    sources = await report_service.get_lead_sources(
        db, tenant_id=tenant_id, start_date=start_date, end_date=end_date
    )
    return ok(LeadReportsResponse(tenant_id=tenant_id, sources=sources).model_dump())


@router.get("/support", response_model=ApiResponse[SupportReportsResponse])
async def get_support_reports(
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    _: None = _read,
):
    """Get support ticket metrics by status."""
    metrics = await report_service.get_support_metrics(db, tenant_id=tenant_id)
    return ok(SupportReportsResponse(tenant_id=tenant_id, metrics=metrics).model_dump())


@router.get("/finance", response_model=ApiResponse[FinanceReportsResponse])
async def get_finance_reports(
    start_date: date | None = Query(None, description="Filter from date (YYYY-MM-DD)"),
    end_date: date | None = Query(None, description="Filter to date (YYYY-MM-DD)"),
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    _: None = _read,
):
    """
    Get financial report: total invoiced, total collected, outstanding balance,
    overdue invoices count/amount, and invoice summary by status.
    """
    data = await report_service.get_finance_report(
        db, tenant_id=tenant_id, start_date=start_date, end_date=end_date
    )
    return ok(FinanceReportsResponse.model_validate(data).model_dump())


@router.get("/dashboard/export")
async def export_dashboard_csv(
    start_date: date | None = Query(None, description="Filter from date (YYYY-MM-DD)"),
    end_date: date | None = Query(None, description="Filter to date (YYYY-MM-DD)"),
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    _: None = _read,
):
    """Export dashboard KPIs as CSV."""
    data = await report_service.get_dashboard_kpis(
        db, tenant_id=tenant_id, start_date=start_date, end_date=end_date
    )
    
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(['Metric', 'Value'])
    writer.writerow(['Total Leads', data.get('total_leads', 0)])
    writer.writerow(['Total Customers', data.get('total_customers', 0)])
    writer.writerow(['Total Companies', data.get('total_companies', 0)])
    writer.writerow(['Open Deals', data.get('open_deals', 0)])
    writer.writerow(['Total Revenue', data.get('total_revenue', 0)])
    writer.writerow(['Open Tickets', data.get('open_tickets', 0)])
    writer.writerow(['Upcoming Tasks', data.get('upcoming_tasks', 0)])
    
    output.seek(0)
    return StreamingResponse(
        io.BytesIO(output.getvalue().encode('utf-8')),
        media_type='text/csv',
        headers={'Content-Disposition': 'attachment; filename=dashboard-report.csv'}
    )


@router.get("/sales/export")
async def export_sales_csv(
    start_date: date | None = Query(None, description="Filter from date (YYYY-MM-DD)"),
    end_date: date | None = Query(None, description="Filter to date (YYYY-MM-DD)"),
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    _: None = _read,
):
    """Export sales trends as CSV."""
    trends = await report_service.get_sales_trends(
        db, tenant_id=tenant_id, start_date=start_date, end_date=end_date
    )
    
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(['Month', 'Revenue', 'Closed Deals'])
    for trend in trends:
        writer.writerow([trend.get('month'), trend.get('revenue', 0), trend.get('closed_deals', 0)])
    
    output.seek(0)
    return StreamingResponse(
        io.BytesIO(output.getvalue().encode('utf-8')),
        media_type='text/csv',
        headers={'Content-Disposition': 'attachment; filename=sales-report.csv'}
    )


@router.get("/leads/export")
async def export_leads_csv(
    start_date: date | None = Query(None, description="Filter from date (YYYY-MM-DD)"),
    end_date: date | None = Query(None, description="Filter to date (YYYY-MM-DD)"),
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    _: None = _read,
):
    """Export lead sources as CSV."""
    sources = await report_service.get_lead_sources(
        db, tenant_id=tenant_id, start_date=start_date, end_date=end_date
    )
    
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(['Source', 'Count', 'Conversion Rate'])
    for source in sources:
        writer.writerow([source.get('source'), source.get('count', 0), source.get('conversion_rate', 0)])
    
    output.seek(0)
    return StreamingResponse(
        io.BytesIO(output.getvalue().encode('utf-8')),
        media_type='text/csv',
        headers={'Content-Disposition': 'attachment; filename=leads-report.csv'}
    )


@router.get("/support/export")
async def export_support_csv(
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    _: None = _read,
):
    """Export support metrics as CSV."""
    metrics = await report_service.get_support_metrics(db, tenant_id=tenant_id)
    
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(['Status', 'Count', 'Avg Resolution Time (min)'])
    for metric in metrics:
        writer.writerow([metric.get('status'), metric.get('count', 0), metric.get('avg_resolution_time_minutes', 0)])
    
    output.seek(0)
    return StreamingResponse(
        io.BytesIO(output.getvalue().encode('utf-8')),
        media_type='text/csv',
        headers={'Content-Disposition': 'attachment; filename=support-report.csv'}
    )


@router.get("/finance/export")
async def export_finance_csv(
    start_date: date | None = Query(None, description="Filter from date (YYYY-MM-DD)"),
    end_date: date | None = Query(None, description="Filter to date (YYYY-MM-DD)"),
    db: AsyncSession = Depends(get_db),
    tenant_id: uuid.UUID = Depends(get_current_tenant_id),
    _: None = _read,
):
    """Export finance report as CSV."""
    data = await report_service.get_finance_report(
        db, tenant_id=tenant_id, start_date=start_date, end_date=end_date
    )
    
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(['Metric', 'Value'])
    writer.writerow(['Total Invoiced', data.get('total_invoiced', 0)])
    writer.writerow(['Total Collected', data.get('total_collected', 0)])
    writer.writerow(['Outstanding Balance', data.get('outstanding_balance', 0)])
    writer.writerow(['Overdue Count', data.get('overdue_count', 0)])
    writer.writerow(['Overdue Amount', data.get('overdue_amount', 0)])
    
    writer.writerow([])
    writer.writerow(['Invoice Summary by Status'])
    writer.writerow(['Status', 'Count', 'Total Amount'])
    for summary in data.get('invoice_summary', []):
        writer.writerow([summary.get('status'), summary.get('count', 0), summary.get('total_amount', 0)])
    
    output.seek(0)
    return StreamingResponse(
        io.BytesIO(output.getvalue().encode('utf-8')),
        media_type='text/csv',
        headers={'Content-Disposition': 'attachment; filename=finance-report.csv'}
    )
