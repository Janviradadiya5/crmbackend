import uuid
from datetime import date, datetime
from sqlalchemy import String, Integer, Numeric, Date, ForeignKey, DateTime
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import TenantBaseModel

class Deal(TenantBaseModel):
    __tablename__ = "deals"

    name: Mapped[str] = mapped_column(String, index=True)
    amount: Mapped[float] = mapped_column(Numeric(15, 2), default=0.0)
    
    # New, Contacted, Qualified, Proposal, Negotiation, Won, Lost
    stage: Mapped[str] = mapped_column(String, index=True)
    
    probability: Mapped[int] = mapped_column(Integer, default=0)
    
    # Lost reason tracking for lost deals
    lost_reason: Mapped[str | None] = mapped_column(String, nullable=True)
    
    # Aging tracker - when did the deal enter its current stage
    stage_changed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    
    expected_close_date: Mapped[date] = mapped_column(Date, nullable=False)
    actual_close_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    
    customer_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("customers.id", ondelete="SET NULL"), nullable=True)
    company_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("companies.id", ondelete="SET NULL"), nullable=False)
    owner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
