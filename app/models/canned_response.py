"""
CannedResponse model — pre-written responses for common ticket scenarios.
"""
import uuid
from sqlalchemy import String, Text, ForeignKey
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import TenantBaseModel


class CannedResponse(TenantBaseModel):
    """Pre-written response templates for support tickets."""
    __tablename__ = "canned_responses"

    name: Mapped[str] = mapped_column(String, index=True)
    category: Mapped[str] = mapped_column(String, index=True)  # e.g., "billing", "technical", "general"
    subject: Mapped[str] = mapped_column(String)
    body: Mapped[str] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(default=True)
