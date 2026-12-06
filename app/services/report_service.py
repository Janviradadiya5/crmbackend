"""
ReportService — Aggregates data and manages Materialized Views for the CRM dashboard.
"""
import logging
import uuid
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from fastapi import HTTPException

logger = logging.getLogger(__name__)

# SQL Definitions for Materialized Views
MV_DASHBOARD_KPIS = """
CREATE MATERIALIZED VIEW IF NOT EXISTS mv_dashboard_kpis AS
SELECT
    t.id AS tenant_id,
    (SELECT COUNT(*) FROM leads l WHERE l.tenant_id = t.id AND l.is_deleted = false) AS total_leads,
    (SELECT COUNT(*) FROM customers c WHERE c.tenant_id = t.id AND c.is_deleted = false) AS total_customers,
    (SELECT COUNT(*) FROM companies co WHERE co.tenant_id = t.id AND co.is_deleted = false) AS total_companies,
    (SELECT COUNT(*) FROM deals d WHERE d.tenant_id = t.id AND d.stage NOT IN ('Won', 'Lost') AND d.is_deleted = false) AS open_deals,
    COALESCE((SELECT SUM(i.total_amount) FROM invoices i WHERE i.tenant_id = t.id AND i.is_deleted = false AND i.status != 'Cancelled'), 0) AS total_revenue,
    (SELECT COUNT(*) FROM tickets tk WHERE tk.tenant_id = t.id AND tk.status NOT IN ('Resolved', 'Closed') AND tk.is_deleted = false) AS open_tickets,
    (SELECT COUNT(*) FROM tasks ta WHERE ta.tenant_id = t.id AND ta.status = 'Pending' AND ta.due_date >= CURRENT_DATE AND ta.is_deleted = false) AS upcoming_tasks
FROM tenants t;
"""

MV_SALES_TRENDS = """
CREATE MATERIALIZED VIEW IF NOT EXISTS mv_sales_trends AS
SELECT
    d.tenant_id,
    TO_CHAR(d.created_at, 'YYYY-MM') AS month,
    COUNT(d.id) AS closed_deals,
    COALESCE(SUM(d.amount), 0) AS revenue
FROM deals d
WHERE d.stage = 'Won' AND d.is_deleted = false
GROUP BY d.tenant_id, TO_CHAR(d.created_at, 'YYYY-MM')
ORDER BY month DESC;
"""

MV_LEAD_SOURCES = """
CREATE MATERIALIZED VIEW IF NOT EXISTS mv_lead_sources AS
SELECT
    tenant_id,
    source,
    COUNT(id) AS count,
    ROUND(
        (SUM(CASE WHEN status = 'Won' THEN 1 ELSE 0 END)::numeric / COUNT(id)::numeric) * 100, 2
    ) AS conversion_rate
FROM leads
WHERE is_deleted = false
GROUP BY tenant_id, source;
"""

MV_SUPPORT_METRICS = """
CREATE MATERIALIZED VIEW IF NOT EXISTS mv_support_metrics AS
SELECT
    tenant_id,
    status,
    COUNT(id) AS count,
    AVG(resolution_time_minutes) AS avg_resolution_time_minutes
FROM tickets
WHERE is_deleted = false
GROUP BY tenant_id, status;
"""


async def init_materialized_views(db: AsyncSession):
    """Initializes all materialized views if they don't exist."""
    try:
        await db.execute(text(MV_DASHBOARD_KPIS))
        await db.execute(text(MV_SALES_TRENDS))
        await db.execute(text(MV_LEAD_SOURCES))
        await db.execute(text(MV_SUPPORT_METRICS))
        
        # Create unique indexes to allow CONCURRENTLY refresh
        await db.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS idx_mv_dashboard_kpis_tenant ON mv_dashboard_kpis(tenant_id);"))
        await db.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS idx_mv_sales_trends_tenant_month ON mv_sales_trends(tenant_id, month);"))
        await db.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS idx_mv_lead_sources_tenant_source ON mv_lead_sources(tenant_id, source);"))
        await db.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS idx_mv_support_metrics_tenant_status ON mv_support_metrics(tenant_id, status);"))
        
        await db.commit()
        logger.info("Materialized views initialized successfully.")
    except Exception as e:
        await db.rollback()
        logger.error(f"Failed to initialize materialized views: {e}")


async def refresh_materialized_views(db: AsyncSession):
    """Refreshes the materialized views concurrently."""
    try:
        # CONCURRENTLY requires auto-commit mode in psycopg, but we can just do standard refresh if concurrently fails
        # In SQLAlchemy async, we can just run the refresh
        await db.execute(text("REFRESH MATERIALIZED VIEW mv_dashboard_kpis;"))
        await db.execute(text("REFRESH MATERIALIZED VIEW mv_sales_trends;"))
        await db.execute(text("REFRESH MATERIALIZED VIEW mv_lead_sources;"))
        await db.execute(text("REFRESH MATERIALIZED VIEW mv_support_metrics;"))
        await db.commit()
        logger.info("Materialized views refreshed.")
    except Exception as e:
        await db.rollback()
        logger.error(f"Failed to refresh materialized views: {e}")
        raise HTTPException(status_code=500, detail="Failed to refresh reports.")


async def get_dashboard_kpis(
    db: AsyncSession,
    tenant_id: uuid.UUID,
    start_date=None,
    end_date=None,
):
    """
    Get dashboard KPIs with optional date-range filtering.
    When date filters are provided, uses dynamic queries instead of materialized view.
    """
    # If date filters are provided, use dynamic queries
    if start_date or end_date:
        return await _get_dashboard_kpis_dynamic(db, tenant_id, start_date, end_date)
    
    # Otherwise use materialized view for performance
    # If the view is missing (first run), we should initialize it.
    # To be safe, we just try to query it.
    try:
        result = await db.execute(
            text("SELECT * FROM mv_dashboard_kpis WHERE tenant_id = :tenant_id"),
            {"tenant_id": tenant_id}
        )
        row = result.mappings().first()
        if not row:
            kpis = {
                "tenant_id": tenant_id,
                "total_leads": 0, "total_customers": 0, "total_companies": 0,
                "open_deals": 0, "total_revenue": 0.0, "open_tickets": 0, "upcoming_tasks": 0
            }
        else:
            kpis = dict(row)
        
        # Get recent activities (not in materialized view as it's dynamic)
        activities_result = await db.execute(
            text("""
                SELECT id, related_to_type, related_to_id, type, created_at, created_by
                FROM activities
                WHERE tenant_id = :tenant_id AND is_deleted = false
                ORDER BY created_at DESC
                LIMIT 10
            """),
            {"tenant_id": tenant_id}
        )
        kpis["recent_activities"] = [dict(row) for row in activities_result.mappings().all()]
        
        return kpis
    except Exception:
        # Fallback if view doesn't exist yet - initialize once without retry
        await db.rollback()
        await init_materialized_views(db)
        # Return default KPIs after initialization instead of retrying
        return {
            "tenant_id": tenant_id,
            "total_leads": 0, "total_customers": 0, "total_companies": 0,
            "open_deals": 0, "total_revenue": 0.0, "open_tickets": 0, "upcoming_tasks": 0,
            "recent_activities": []
        }


async def _get_dashboard_kpis_dynamic(
    db: AsyncSession,
    tenant_id: uuid.UUID,
    start_date=None,
    end_date=None,
):
    """
    Calculate dashboard KPIs dynamically with date filters.
    Similar to get_finance_report approach.
    """
    # Build date filters
    date_filters = "AND tenant_id = :tenant_id AND is_deleted = false"
    params: dict = {"tenant_id": str(tenant_id)}

    if start_date:
        date_filters += " AND created_at >= :start_date"
        params["start_date"] = start_date
    if end_date:
        date_filters += " AND created_at <= :end_date"
        params["end_date"] = end_date

    # Calculate each KPI with date filter
    kpis = {"tenant_id": tenant_id, "start_date": start_date, "end_date": end_date}

    # Total leads
    leads_result = await db.execute(
        text(f"SELECT COUNT(*) AS count FROM leads WHERE 1=1 {date_filters}"),
        params
    )
    kpis["total_leads"] = int(leads_result.scalar() or 0)

    # Total customers
    customers_result = await db.execute(
        text(f"SELECT COUNT(*) AS count FROM customers WHERE 1=1 {date_filters}"),
        params
    )
    kpis["total_customers"] = int(customers_result.scalar() or 0)

    # Total companies
    companies_result = await db.execute(
        text(f"SELECT COUNT(*) AS count FROM companies WHERE 1=1 {date_filters}"),
        params
    )
    kpis["total_companies"] = int(companies_result.scalar() or 0)

    # Open deals (exclude Won/Lost)
    deals_result = await db.execute(
        text(f"""
            SELECT COUNT(*) AS count 
            FROM deals 
            WHERE stage NOT IN ('Won', 'Lost') {date_filters}
        """),
        params
    )
    kpis["open_deals"] = int(deals_result.scalar() or 0)

    # Total revenue from invoices
    revenue_result = await db.execute(
        text(f"""
            SELECT COALESCE(SUM(total_amount), 0) AS total 
            FROM invoices 
            WHERE status != 'Cancelled' {date_filters}
        """),
        params
    )
    kpis["total_revenue"] = float(revenue_result.scalar() or 0)

    # Open tickets
    tickets_result = await db.execute(
        text(f"""
            SELECT COUNT(*) AS count 
            FROM tickets 
            WHERE status NOT IN ('Resolved', 'Closed') {date_filters}
        """),
        params
    )
    kpis["open_tickets"] = int(tickets_result.scalar() or 0)

    # Upcoming tasks
    tasks_result = await db.execute(
        text(f"""
            SELECT COUNT(*) AS count 
            FROM tasks 
            WHERE status = 'Pending' AND due_date >= CURRENT_DATE {date_filters}
        """),
        params
    )
    kpis["upcoming_tasks"] = int(tasks_result.scalar() or 0)

    # Recent activities (with date filter if provided)
    activities_filters = "AND tenant_id = :tenant_id AND is_deleted = false"
    activities_params = {"tenant_id": str(tenant_id)}
    
    if start_date:
        activities_filters += " AND created_at >= :start_date"
        activities_params["start_date"] = start_date
    if end_date:
        activities_filters += " AND created_at <= :end_date"
        activities_params["end_date"] = end_date

    activities_result = await db.execute(
        text(f"""
            SELECT id, related_to_type, related_to_id, type, created_at, created_by
            FROM activities
            WHERE 1=1 {activities_filters}
            ORDER BY created_at DESC
            LIMIT 10
        """),
        activities_params
    )
    kpis["recent_activities"] = [dict(row) for row in activities_result.mappings().all()]

    return kpis


async def get_sales_trends(db: AsyncSession, tenant_id: uuid.UUID, start_date=None, end_date=None):
    """
    Get sales trends with optional date-range filtering.
    When date filters are provided, uses dynamic queries instead of materialized view.
    """
    # If date filters are provided, use dynamic queries
    if start_date or end_date:
        return await _get_sales_trends_dynamic(db, tenant_id, start_date, end_date)
    
    # Otherwise use materialized view for performance
    try:
        result = await db.execute(
            text("SELECT * FROM mv_sales_trends WHERE tenant_id = :tenant_id ORDER BY month ASC"),
            {"tenant_id": tenant_id}
        )
        return [dict(row) for row in result.mappings().all()]
    except Exception:
        await db.rollback()
        await init_materialized_views(db)
        return await get_sales_trends(db, tenant_id)


async def _get_sales_trends_dynamic(db: AsyncSession, tenant_id: uuid.UUID, start_date=None, end_date=None):
    """
    Calculate sales trends dynamically with date filters.
    """
    # Build date filters
    date_filters = "AND tenant_id = :tenant_id AND is_deleted = false"
    params: dict = {"tenant_id": str(tenant_id)}

    if start_date:
        date_filters += " AND created_at >= :start_date"
        params["start_date"] = start_date
    if end_date:
        date_filters += " AND created_at <= :end_date"
        params["end_date"] = end_date

    result = await db.execute(
        text(f"""
            SELECT
                TO_CHAR(created_at, 'YYYY-MM') AS month,
                COUNT(id) AS closed_deals,
                COALESCE(SUM(amount), 0) AS revenue
            FROM deals
            WHERE stage = 'Won' {date_filters}
            GROUP BY TO_CHAR(created_at, 'YYYY-MM')
            ORDER BY month ASC
        """),
        params
    )
    return [dict(row) for row in result.mappings().all()]


async def get_lead_sources(db: AsyncSession, tenant_id: uuid.UUID, start_date=None, end_date=None):
    """
    Get lead sources with optional date-range filtering.
    When date filters are provided, uses dynamic queries instead of materialized view.
    """
    # If date filters are provided, use dynamic queries
    if start_date or end_date:
        return await _get_lead_sources_dynamic(db, tenant_id, start_date, end_date)
    
    # Otherwise use materialized view for performance
    try:
        result = await db.execute(
            text("SELECT * FROM mv_lead_sources WHERE tenant_id = :tenant_id"),
            {"tenant_id": tenant_id}
        )
        return [dict(row) for row in result.mappings().all()]
    except Exception:
        await db.rollback()
        await init_materialized_views(db)
        return await get_lead_sources(db, tenant_id)


async def _get_lead_sources_dynamic(db: AsyncSession, tenant_id: uuid.UUID, start_date=None, end_date=None):
    """
    Calculate lead sources dynamically with date filters.
    """
    # Build date filters
    date_filters = "AND tenant_id = :tenant_id AND is_deleted = false"
    params: dict = {"tenant_id": str(tenant_id)}

    if start_date:
        date_filters += " AND created_at >= :start_date"
        params["start_date"] = start_date
    if end_date:
        date_filters += " AND created_at <= :end_date"
        params["end_date"] = end_date

    result = await db.execute(
        text(f"""
            SELECT
                source,
                COUNT(id) AS count,
                ROUND(
                    (SUM(CASE WHEN status = 'Won' THEN 1 ELSE 0 END)::numeric / COUNT(id)::numeric) * 100, 2
                ) AS conversion_rate
            FROM leads
            WHERE 1=1 {date_filters}
            GROUP BY source
        """),
        params
    )
    return [dict(row) for row in result.mappings().all()]


async def get_support_metrics(db: AsyncSession, tenant_id: uuid.UUID):
    try:
        result = await db.execute(
            text("SELECT * FROM mv_support_metrics WHERE tenant_id = :tenant_id"),
            {"tenant_id": tenant_id}
        )
        return [dict(row) for row in result.mappings().all()]
    except Exception:
        await db.rollback()
        await init_materialized_views(db)
        return await get_support_metrics(db, tenant_id)


async def get_finance_report(
    db: AsyncSession,
    tenant_id: uuid.UUID,
    start_date=None,
    end_date=None,
) -> dict:
    """
    Real-time finance report: invoice totals, payments collected, outstanding balance,
    overdue count/amount, and per-status breakdown.
    Queries live invoice and payment tables directly (not materialized view — finance data
    changes in real time and must always be current).
    """
    import decimal
    from sqlalchemy import case

    # Build date filters for invoices
    date_filters = "AND i.tenant_id = :tenant_id AND i.is_deleted = false"
    params: dict = {"tenant_id": str(tenant_id)}

    if start_date:
        date_filters += " AND i.created_at >= :start_date"
        params["start_date"] = start_date  # pass as date object, asyncpg handles it
    if end_date:
        date_filters += " AND i.created_at <= :end_date"
        params["end_date"] = end_date  # pass as date object, asyncpg handles it

    # Total invoiced and collected
    totals_sql = text(f"""
        SELECT
            COALESCE(SUM(i.total_amount), 0)  AS total_invoiced,
            COALESCE(SUM(i.amount_paid), 0)   AS total_collected
        FROM invoices i
        WHERE 1=1 {date_filters}
    """)
    totals_result = await db.execute(totals_sql, params)
    totals_row = totals_result.mappings().first()
    total_invoiced = float(totals_row["total_invoiced"] or 0)
    total_collected = float(totals_row["total_collected"] or 0)
    outstanding_balance = total_invoiced - total_collected

    # Overdue invoices
    overdue_sql = text(f"""
        SELECT
            COUNT(*)                          AS overdue_count,
            COALESCE(SUM(i.total_amount), 0)  AS overdue_amount
        FROM invoices i
        WHERE i.status = 'Overdue' {date_filters}
    """)
    overdue_result = await db.execute(overdue_sql, params)
    overdue_row = overdue_result.mappings().first()
    overdue_count = int(overdue_row["overdue_count"] or 0)
    overdue_amount = float(overdue_row["overdue_amount"] or 0)

    # Per-status breakdown
    summary_sql = text(f"""
        SELECT
            i.status,
            COUNT(*)                          AS count,
            COALESCE(SUM(i.total_amount), 0)  AS total_amount
        FROM invoices i
        WHERE 1=1 {date_filters}
        GROUP BY i.status
        ORDER BY i.status
    """)
    summary_result = await db.execute(summary_sql, params)
    invoice_summary = [
        {
            "status": row["status"],
            "count": int(row["count"]),
            "total_amount": float(row["total_amount"] or 0),
        }
        for row in summary_result.mappings().all()
    ]

    return {
        "tenant_id": tenant_id,
        "start_date": start_date,
        "end_date": end_date,
        "total_invoiced": total_invoiced,
        "total_collected": total_collected,
        "outstanding_balance": outstanding_balance,
        "overdue_count": overdue_count,
        "overdue_amount": overdue_amount,
        "invoice_summary": invoice_summary,
    }
