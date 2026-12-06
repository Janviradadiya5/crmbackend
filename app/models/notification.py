"""
Notification Model
In-app notifications for users. Populated by automation rules or system events.
"""
import uuid
from sqlalchemy import String, Boolean
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import TenantBaseModel


class Notification(TenantBaseModel):
    __tablename__ = "notifications"

    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), index=True)

    # Type: automation_trigger, payment_received, ticket_updated, etc.
    type: Mapped[str] = mapped_column(String, index=True)
    message: Mapped[str] = mapped_column(String)

    is_read: Mapped[bool] = mapped_column(Boolean, default=False, index=True)

    # Optional link to take the user to the relevant page
    action_url: Mapped[str | None] = mapped_column(String, nullable=True)
