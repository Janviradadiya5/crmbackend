import uuid
from datetime import date
from sqlalchemy import String, Numeric, Date, ForeignKey
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import TenantBaseModel


class Quotation(TenantBaseModel):
    __tablename__ = "quotations"

    # Auto-generated in service — e.g., QT-2024-0001 (unique per tenant)
    quote_number: Mapped[str] = mapped_column(String, index=True)

    customer_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("customers.id", ondelete="RESTRICT")
    )
    deal_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("deals.id", ondelete="SET NULL"), nullable=True
    )

    # Draft → Sent → Accepted / Rejected / Expired / Archived
    status: Mapped[str] = mapped_column(String, default="Draft", index=True)

    # ── FINANCIAL TOTALS — computed atomically on create ──────────────────────
    subtotal: Mapped[float] = mapped_column(Numeric(15, 2), default=0.0)
    discount_amount: Mapped[float] = mapped_column(Numeric(15, 2), default=0.0)
    tax_amount: Mapped[float] = mapped_column(Numeric(15, 2), default=0.0)
    total_amount: Mapped[float] = mapped_column(Numeric(15, 2), default=0.0)

    valid_until: Mapped[date] = mapped_column(Date, nullable=False)

    # MinIO object path after PDF generation (null until PDF is generated)
    pdf_path: Mapped[str | None] = mapped_column(String, nullable=True)

    # Public acceptance token for customer-facing acceptance link
    acceptance_token: Mapped[str | None] = mapped_column(String, nullable=True, unique=True, index=True)

    @property
    def quotation_number(self) -> str:
        return self.quote_number
