import uuid
from sqlalchemy import String, Numeric, ForeignKey
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import TenantBaseModel


class LineItem(TenantBaseModel):
    """
    Shared line-item table used by both Quotations and Invoices.

    Polymorphic: parent_type="Quotation" or "Invoice", parent_id=UUID.
    No DB-level FK on parent_id — enforced in service layer (same pattern as Tasks).

    IMMUTABILITY RULE (enforced in service layer):
    item_name_snapshot, unit_price_snapshot, tax_rate_snapshot and line_total
    are written ONCE at creation time and NEVER updated, even if the original
    product's price changes later.  This satisfies flow.md Financial Immutability.
    """
    __tablename__ = "line_items"

    # Polymorphic parent — "Quotation" | "Invoice"
    parent_type: Mapped[str] = mapped_column(String, index=True)
    parent_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), index=True)

    # Optional reference to catalog product — nullable so manual line items are allowed
    product_service_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("products_services.id", ondelete="SET NULL"),
        nullable=True,
    )

    # ── SNAPSHOT FIELDS — written once, immutable thereafter ──────────────────
    item_name_snapshot: Mapped[str] = mapped_column(String)
    quantity: Mapped[float] = mapped_column(Numeric(15, 3))
    unit_price_snapshot: Mapped[float] = mapped_column(Numeric(15, 2))
    tax_rate_snapshot: Mapped[float] = mapped_column(Numeric(5, 4), default=0.0)

    # Stored computed value: qty × unit_price_snapshot (before tax)
    line_total: Mapped[float] = mapped_column(Numeric(15, 2))
