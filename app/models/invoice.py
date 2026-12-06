import uuid
from datetime import date
from sqlalchemy import String, Numeric, Date, ForeignKey
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import TenantBaseModel


class Invoice(TenantBaseModel):
    __tablename__ = "invoices"

    # Auto-generated in service — e.g., INV-2024-0001 (unique per tenant)
    invoice_number: Mapped[str] = mapped_column(String, index=True)

    customer_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("customers.id", ondelete="RESTRICT")
    )
    deal_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("deals.id", ondelete="SET NULL"), nullable=True
    )
    quotation_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("quotations.id", ondelete="SET NULL"), nullable=True
    )

    # Draft, Sent, Paid, Partial, Overdue, Cancelled, Archived
    status: Mapped[str] = mapped_column(String, default="Draft", index=True)

    # ── FINANCIAL TOTALS — computed atomically on create ──────────────────────
    subtotal: Mapped[float] = mapped_column(Numeric(15, 2), default=0.0)
    discount_amount: Mapped[float] = mapped_column(Numeric(15, 2), default=0.0)
    tax_amount: Mapped[float] = mapped_column(Numeric(15, 2), default=0.0)
    total_amount: Mapped[float] = mapped_column(Numeric(15, 2), default=0.0)
    amount_paid: Mapped[float] = mapped_column(Numeric(15, 2), default=0.0)

    due_date: Mapped[date] = mapped_column(Date, nullable=False)

    # Recurring invoice configuration (e.g., "monthly", "weekly", "yearly")
    recurrence_rule: Mapped[str | None] = mapped_column(String, nullable=True)

    # Next date the cron job should generate a new invoice clone.
    # Set on create when recurrence_rule is provided; advanced after each clone.
    next_invoice_date: Mapped[date | None] = mapped_column(Date, nullable=True)

    # For recurring invoices, track the parent invoice
    parent_invoice_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("invoices.id", ondelete="SET NULL"), nullable=True
    )

    # MinIO object path after PDF generation (null until PDF is generated)
    pdf_path: Mapped[str | None] = mapped_column(String, nullable=True)
