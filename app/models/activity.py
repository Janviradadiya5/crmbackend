"""
Activity Timeline Model
Tracks all CRM events: calls, emails, meetings, notes, status changes.
Polymorphic via related_to_type + related_to_id (no hard FK — enforced in service layer).
"""
import uuid
from sqlalchemy import String, Text
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import TenantBaseModel


class Activity(TenantBaseModel):
    __tablename__ = "activities"

    # Type: Call, Email, Meeting, Note, StatusChange
    type: Mapped[str] = mapped_column(String, index=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Polymorphic relationship — Lead, Customer, Deal, Ticket, Contact
    related_to_type: Mapped[str] = mapped_column(String, index=True)
    related_to_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), index=True)

    # The user who performed this activity
    performed_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), index=True)

    # Dynamic properties: old_status, new_status, call_duration, etc.
    metadata_: Mapped[dict | None] = mapped_column("metadata", JSONB, nullable=True)
