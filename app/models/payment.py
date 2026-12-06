import uuid
from datetime import datetime, timezone
from sqlalchemy import String, Numeric, DateTime, Text, ForeignKey
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import TenantBaseModel


class Payment(TenantBaseModel):
    __tablename__ = "payments"

    invoice_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("invoices.id", ondelete="CASCADE"), index=True
    )
    
    amount: Mapped[float] = mapped_column(Numeric(15, 2))
    
    payment_date: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )
    
    # e.g., Stripe, Bank Transfer, Cash, Check, Credit Card
    payment_method: Mapped[str] = mapped_column(String, index=True)
    
    # External reference (e.g., Stripe charge ID)
    transaction_id: Mapped[str | None] = mapped_column(String, nullable=True)
    
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
