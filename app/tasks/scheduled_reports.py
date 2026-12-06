"""
Scheduled Reports task.

Polls for ScheduledReport records whose next_send_at <= now() and emails
them to the configured recipients. Runs periodically via the TaskIQ worker.

Usage (called from the worker process on a schedule):
    await dispatch_due_scheduled_reports.kiq()

The worker container in docker-compose starts this module automatically.
"""
import uuid
import logging
from datetime import datetime, timezone

from app.tasks.broker import broker
from app.db.session import AsyncSessionLocal

logger = logging.getLogger(__name__)


@broker.task(task_name="dispatch_due_scheduled_reports")
async def dispatch_due_scheduled_reports() -> None:
    """
    Finds all ScheduledReport records that are due (next_send_at <= now)
    and dispatches an individual delivery task for each one.

    Called by scheduler.py::send_scheduled_reports() every hour (that is the
    single registered cron entry). The schedule decorator has been intentionally
    removed here to prevent duplicate execution — do not re-add it.
    """
    from sqlalchemy import select
    from app.models.scheduled_report import ScheduledReport

    now = datetime.now(timezone.utc)
    logger.info(f"[SCHEDULED_REPORTS] Checking for due reports at {now.isoformat()}")

    async with AsyncSessionLocal() as db:
        result = await db.execute(
            select(ScheduledReport).where(
                ScheduledReport.is_deleted == False,
                ScheduledReport.is_active == True,
                ScheduledReport.next_send_at <= now,
            )
        )
        due_reports = result.scalars().all()

        if not due_reports:
            logger.info("[SCHEDULED_REPORTS] No reports due at this time.")
            return

        logger.info(f"[SCHEDULED_REPORTS] Found {len(due_reports)} due reports — dispatching.")
        for report in due_reports:
            await send_scheduled_report.kiq(
                report_id=str(report.id),
                tenant_id=str(report.tenant_id),
            )


@broker.task(task_name="send_scheduled_report", retry_on_error=True, max_retries=3)
async def send_scheduled_report(report_id: str, tenant_id: str) -> None:
    """
    Generates and emails a single scheduled report.
    Fetches live data from the reports service, renders it, and sends via SMTP.
    Updates last_sent_at and next_send_at after a successful send.
    """
    from sqlalchemy import select
    from app.models.scheduled_report import ScheduledReport
    from app.services import report_service
    from app.services.scheduled_report_service import update_last_sent
    from app.tasks.emails import send_email_task

    report_uuid = uuid.UUID(report_id)
    tenant_uuid = uuid.UUID(tenant_id)

    logger.info(f"[SCHEDULED_REPORTS] Sending report={report_id} for tenant={tenant_id}")

    async with AsyncSessionLocal() as db:
        result = await db.execute(
            select(ScheduledReport).where(
                ScheduledReport.id == report_uuid,
                ScheduledReport.tenant_id == tenant_uuid,
                ScheduledReport.is_deleted == False,
            )
        )
        report = result.scalar_one_or_none()

        if not report:
            logger.warning(f"[SCHEDULED_REPORTS] Report {report_id} not found — skipping.")
            return

        # ── Fetch report data based on report_type ────────────────────────────
        try:
            report_type = report.report_type.lower() if report.report_type else "dashboard"

            if report_type == "sales":
                data = await report_service.get_sales_trends(db, tenant_id=tenant_uuid)
                subject = f"[CRM] Sales Report — {_today_str()}"
                body_html = _render_sales_report(data)

            elif report_type == "leads":
                data = await report_service.get_lead_sources(db, tenant_id=tenant_uuid)
                subject = f"[CRM] Lead Sources Report — {_today_str()}"
                body_html = _render_leads_report(data)

            elif report_type == "support":
                data = await report_service.get_support_metrics(db, tenant_id=tenant_uuid)
                subject = f"[CRM] Support Metrics Report — {_today_str()}"
                body_html = _render_support_report(data)

            elif report_type == "finance":
                data = await report_service.get_finance_report(db, tenant_id=tenant_uuid)
                subject = f"[CRM] Finance Report — {_today_str()}"
                body_html = _render_finance_report(data)

            else:
                # Default: dashboard KPIs
                data = await report_service.get_dashboard_kpis(db, tenant_id=tenant_uuid)
                subject = f"[CRM] Dashboard KPI Report — {_today_str()}"
                body_html = _render_dashboard_report(data)

        except Exception as exc:
            logger.error(f"[SCHEDULED_REPORTS] Failed to fetch data for report {report_id}: {exc}", exc_info=True)
            raise

        # ── Send to each recipient ────────────────────────────────────────────
        recipients = report.recipients or []
        if not recipients:
            logger.warning(f"[SCHEDULED_REPORTS] Report {report_id} has no recipients — skipping send.")
        else:
            for email in recipients:
                await send_email_task.kiq(
                    to_email=email,
                    subject=subject,
                    body=body_html,
                    tenant_id=tenant_id,
                )
            logger.info(f"[SCHEDULED_REPORTS] Queued report '{report.name}' to {len(recipients)} recipient(s).")

        # ── Update scheduling timestamps ──────────────────────────────────────
        await update_last_sent(db, report_id=report_uuid, tenant_id=tenant_uuid)
        logger.info(f"[SCHEDULED_REPORTS] Report {report_id} sent and next_send_at updated.")


# ── HTML renderers ────────────────────────────────────────────────────────────

def _today_str() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _render_dashboard_report(data: dict) -> str:
    return f"""<!DOCTYPE html>
<html><head><style>
  body {{ font-family: Arial, sans-serif; padding: 30px; color: #333; }}
  h1 {{ color: #2563eb; }} table {{ border-collapse: collapse; width: 100%; }}
  th, td {{ border: 1px solid #ddd; padding: 10px; text-align: left; }}
  th {{ background: #f3f4f6; }}
</style></head><body>
  <h1>Dashboard KPI Report</h1>
  <p>Generated: {_today_str()}</p>
  <table>
    <tr><th>Metric</th><th>Value</th></tr>
    <tr><td>Total Leads</td><td>{data.get('total_leads', 0)}</td></tr>
    <tr><td>Total Customers</td><td>{data.get('total_customers', 0)}</td></tr>
    <tr><td>Total Companies</td><td>{data.get('total_companies', 0)}</td></tr>
    <tr><td>Open Deals</td><td>{data.get('open_deals', 0)}</td></tr>
    <tr><td>Total Revenue</td><td>${data.get('total_revenue', 0):,.2f}</td></tr>
    <tr><td>Open Tickets</td><td>{data.get('open_tickets', 0)}</td></tr>
    <tr><td>Upcoming Tasks</td><td>{data.get('upcoming_tasks', 0)}</td></tr>
  </table>
</body></html>"""


def _render_sales_report(trends: list) -> str:
    rows = "".join(
        f"<tr><td>{r.get('month','')}</td><td>{r.get('closed_deals',0)}</td><td>${float(r.get('revenue',0)):,.2f}</td></tr>"
        for r in trends
    )
    return f"""<!DOCTYPE html>
<html><head><style>
  body {{ font-family: Arial, sans-serif; padding: 30px; }}
  h1 {{ color: #2563eb; }} table {{ border-collapse: collapse; width: 100%; }}
  th, td {{ border: 1px solid #ddd; padding: 10px; }} th {{ background: #f3f4f6; }}
</style></head><body>
  <h1>Sales Trends Report</h1>
  <p>Generated: {_today_str()}</p>
  <table>
    <thead><tr><th>Month</th><th>Closed Deals</th><th>Revenue</th></tr></thead>
    <tbody>{rows or '<tr><td colspan="3">No data</td></tr>'}</tbody>
  </table>
</body></html>"""


def _render_leads_report(sources: list) -> str:
    rows = "".join(
        f"<tr><td>{r.get('source','Unknown')}</td><td>{r.get('count',0)}</td><td>{r.get('conversion_rate',0)}%</td></tr>"
        for r in sources
    )
    return f"""<!DOCTYPE html>
<html><head><style>
  body {{ font-family: Arial, sans-serif; padding: 30px; }}
  h1 {{ color: #2563eb; }} table {{ border-collapse: collapse; width: 100%; }}
  th, td {{ border: 1px solid #ddd; padding: 10px; }} th {{ background: #f3f4f6; }}
</style></head><body>
  <h1>Lead Sources Report</h1>
  <p>Generated: {_today_str()}</p>
  <table>
    <thead><tr><th>Source</th><th>Total Leads</th><th>Conversion Rate</th></tr></thead>
    <tbody>{rows or '<tr><td colspan="3">No data</td></tr>'}</tbody>
  </table>
</body></html>"""


def _render_support_report(metrics: list) -> str:
    rows = "".join(
        f"<tr><td>{r.get('status','')}</td><td>{r.get('count',0)}</td><td>{r.get('avg_resolution_time_minutes') or 'N/A'}</td></tr>"
        for r in metrics
    )
    return f"""<!DOCTYPE html>
<html><head><style>
  body {{ font-family: Arial, sans-serif; padding: 30px; }}
  h1 {{ color: #2563eb; }} table {{ border-collapse: collapse; width: 100%; }}
  th, td {{ border: 1px solid #ddd; padding: 10px; }} th {{ background: #f3f4f6; }}
</style></head><body>
  <h1>Support Metrics Report</h1>
  <p>Generated: {_today_str()}</p>
  <table>
    <thead><tr><th>Status</th><th>Count</th><th>Avg Resolution (min)</th></tr></thead>
    <tbody>{rows or '<tr><td colspan="3">No data</td></tr>'}</tbody>
  </table>
</body></html>"""


def _render_finance_report(data: dict) -> str:
    summary_rows = "".join(
        f"<tr><td>{s.get('status','')}</td><td>{s.get('count',0)}</td><td>${float(s.get('total_amount',0)):,.2f}</td></tr>"
        for s in data.get("invoice_summary", [])
    )
    return f"""<!DOCTYPE html>
<html><head><style>
  body {{ font-family: Arial, sans-serif; padding: 30px; }}
  h1 {{ color: #2563eb; }} table {{ border-collapse: collapse; width: 100%; margin-top: 20px; }}
  th, td {{ border: 1px solid #ddd; padding: 10px; }} th {{ background: #f3f4f6; }}
  .kpi {{ display: inline-block; margin: 10px 20px 10px 0; }}
  .kpi strong {{ display: block; font-size: 24px; color: #2563eb; }}
</style></head><body>
  <h1>Finance Report</h1>
  <p>Generated: {_today_str()}</p>
  <div>
    <span class="kpi">Total Invoiced<strong>${data.get('total_invoiced', 0):,.2f}</strong></span>
    <span class="kpi">Total Collected<strong>${data.get('total_collected', 0):,.2f}</strong></span>
    <span class="kpi">Outstanding<strong>${data.get('outstanding_balance', 0):,.2f}</strong></span>
    <span class="kpi">Overdue Invoices<strong>{data.get('overdue_count', 0)}</strong></span>
  </div>
  <h2>Invoice Breakdown by Status</h2>
  <table>
    <thead><tr><th>Status</th><th>Count</th><th>Total Amount</th></tr></thead>
    <tbody>{summary_rows or '<tr><td colspan="3">No data</td></tr>'}</tbody>
  </table>
</body></html>"""
