import uuid
from datetime import datetime
from sqlalchemy import String, Text, DateTime, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import TenantBaseModel


class ScheduledReport(TenantBaseModel):
    __tablename__ = "scheduled_reports"

    name: Mapped[str] = mapped_column(String, index=True)
    
    # Report type: sales_revenue, deal_win_loss, lead_source, lead_conversion, invoice_summary, outstanding_payments
    report_type: Mapped[str] = mapped_column(String, index=True)
    
    # Schedule: daily, weekly, monthly
    schedule: Mapped[str] = mapped_column(String)
    
    # Recipients (comma-separated emails)
    recipients: Mapped[str] = mapped_column(Text)
    
    # Single recipient email for simplified implementation
    recipient_email: Mapped[str | None] = mapped_column(String, nullable=True)
    
    # Optional filters (JSON string)
    filters: Mapped[str | None] = mapped_column(Text, nullable=True)
    
    # Last sent timestamp
    last_sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    
    # Next scheduled send time
    next_send_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    
    # Whether the report is active
    is_active: Mapped[bool] = mapped_column(default=True)
    
    # User who created this scheduled report
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
