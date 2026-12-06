import uuid
from datetime import datetime
from sqlalchemy import String, Integer, ForeignKey, DateTime
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import TenantBaseModel

class Lead(TenantBaseModel):
    __tablename__ = "leads"

    first_name: Mapped[str] = mapped_column(String)
    last_name: Mapped[str] = mapped_column(String, nullable=False)
    email: Mapped[str | None] = mapped_column(String, index=True, nullable=True)
    phone: Mapped[str | None] = mapped_column(String, nullable=True)
    company_name: Mapped[str | None] = mapped_column(String, nullable=True)
    
    source: Mapped[str | None] = mapped_column(String, nullable=True)  # Website, Referral, Ads
    status: Mapped[str] = mapped_column(String, default="New", index=True)  # New, Contacted, Qualified, Proposal, Won, Lost
    score: Mapped[int] = mapped_column(Integer, default=0)
    
    # Lost reason tracking for lost leads
    lost_reason: Mapped[str | None] = mapped_column(String, nullable=True)
    
    # Aging tracker - when did the lead enter its current status
    status_changed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    
    # The user who manages this lead
    owner_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    
    # Conversion tracking
    converted_to_customer_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("customers.id", ondelete="SET NULL"), nullable=True)
    converted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # Relationships (to be added later if needed):
    # converted_to_customer: Mapped["Customer"] = relationship()
