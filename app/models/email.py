import uuid
from sqlalchemy import String, Text, Boolean, Integer, JSON, ForeignKey
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import TenantBaseModel

class EmailAccount(TenantBaseModel):
    __tablename__ = "email_accounts"
    
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    provider: Mapped[str] = mapped_column(String, index=True) # google, microsoft
    email_address: Mapped[str] = mapped_column(String)
    
    access_token: Mapped[str] = mapped_column(String)
    refresh_token: Mapped[str] = mapped_column(String)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    is_primary: Mapped[bool] = mapped_column(Boolean, default=False)

class EmailTemplate(TenantBaseModel):
    __tablename__ = "email_templates"
    
    name: Mapped[str] = mapped_column(String, index=True)
    subject: Mapped[str] = mapped_column(String)
    body_html: Mapped[str] = mapped_column(Text)
    
class EmailMessage(TenantBaseModel):
    __tablename__ = "email_messages"
    
    # Track emails tied to CRM entities
    related_to_type: Mapped[str | None] = mapped_column(String, nullable=True, index=True)
    related_to_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True, index=True)
    
    subject: Mapped[str] = mapped_column(String)
    to_email: Mapped[str] = mapped_column(String)
    from_email: Mapped[str] = mapped_column(String)
    body_html: Mapped[str | None] = mapped_column(Text, nullable=True)
    
    message_id: Mapped[str] = mapped_column(String, index=True) # Remote message ID for threading
    thread_id: Mapped[str | None] = mapped_column(String, nullable=True, index=True)
    
    status: Mapped[str] = mapped_column(String, default="sent") # sent, opened, clicked
    
class EmailTrackingEvent(TenantBaseModel):
    __tablename__ = "email_tracking_events"
    
    email_message_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("email_messages.id", ondelete="CASCADE"))
    event_type: Mapped[str] = mapped_column(String) # open, click
    ip_address: Mapped[str | None] = mapped_column(String, nullable=True)
    user_agent: Mapped[str | None] = mapped_column(String, nullable=True)
