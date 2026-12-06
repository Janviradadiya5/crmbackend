"""
LoginHistory model — tracks user login sessions for audit and security.

Extends TenantBaseModel (not BaseModel) so that:
  - tenant_id is present and indexed (required by GenericRepository + user_service queries)
  - All standard audit columns (created_by, is_deleted, version, etc.) are present
  - get_login_history() can filter by both user_id AND tenant_id safely
"""
import uuid
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy import String, DateTime, ForeignKey
from sqlalchemy.dialects.postgresql import UUID
from datetime import datetime, timezone

from app.db.base import TenantBaseModel


class LoginHistory(TenantBaseModel):
    """Record of user login sessions for audit trail and security monitoring."""
    __tablename__ = "login_history"

    # The user who logged in — FK to users table
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    ip_address: Mapped[str | None] = mapped_column(String(45), nullable=True)  # IPv6-compatible length
    user_agent: Mapped[str | None] = mapped_column(String(500), nullable=True)

    logged_in_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
    logged_out_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
