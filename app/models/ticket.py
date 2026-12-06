import uuid
from datetime import datetime
from sqlalchemy import String, Text, Integer, Boolean, ForeignKey, DateTime
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import TenantBaseModel


class Ticket(TenantBaseModel):
    __tablename__ = "tickets"

    ticket_number: Mapped[str] = mapped_column(String, index=True)
    customer_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("customers.id", ondelete="SET NULL"),
        index=True, nullable=False
    )
    subject: Mapped[str] = mapped_column(String)
    description: Mapped[str] = mapped_column(Text)
    
    # Open, In Progress, Waiting Customer, Resolved, Closed
    status: Mapped[str] = mapped_column(String, default="Open", index=True)
    
    # Low, Medium, High, Urgent
    priority: Mapped[str] = mapped_column(String, default="Medium", index=True)
    
    assigned_to: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    resolution_time_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    
    # SLA Tracking
    sla_due_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    sla_breached: Mapped[bool] = mapped_column(Boolean, default=False, index=True)


class TicketReply(TenantBaseModel):
    __tablename__ = "ticket_replies"

    ticket_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tickets.id", ondelete="CASCADE"), index=True
    )
    reply_text: Mapped[str] = mapped_column(Text)
    is_internal_note: Mapped[bool] = mapped_column(Boolean, default=False)
    author_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE")
    )
