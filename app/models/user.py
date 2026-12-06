from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy import String, Boolean, ForeignKey, DateTime, Text
import uuid
from datetime import datetime

from app.db.base import TenantBaseModel

class User(TenantBaseModel):
    __tablename__ = "users"

    email: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    hashed_password: Mapped[str] = mapped_column(String(255), nullable=False)
    
    first_name: Mapped[str] = mapped_column(String(100), nullable=False)
    last_name: Mapped[str] = mapped_column(String(100), nullable=False)
    phone: Mapped[str | None] = mapped_column(String(20))
    
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    is_online: Mapped[bool] = mapped_column(Boolean, default=False)
    
    # Profile picture URL
    profile_picture_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    
    # Email signature
    email_signature: Mapped[str | None] = mapped_column(Text, nullable=True)
    
    # Two-factor authentication
    two_factor_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    two_factor_secret: Mapped[str | None] = mapped_column(String(255))
    
    # Token invalidation timestamp - tokens issued before this time are rejected
    token_valid_after: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    
    # Password Reset flow
    reset_password_token: Mapped[str | None] = mapped_column(String(255), index=True)
    reset_password_expires: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    
    role_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("roles.id", ondelete="SET NULL"), nullable=True)
    
    tenant: Mapped["Tenant"] = relationship("Tenant", back_populates="users")
    role: Mapped["Role"] = relationship("Role", back_populates="users")
