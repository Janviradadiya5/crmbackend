from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy import String, JSON
import uuid

from app.db.base import TenantBaseModel

class Role(TenantBaseModel):
    __tablename__ = "roles"

    name: Mapped[str] = mapped_column(String(100), nullable=False)
    description: Mapped[str | None] = mapped_column(String(255))
    
    # Store permissions as JSON, e.g., ["leads:read", "leads:write", "users:manage"]
    permissions: Mapped[list[str]] = mapped_column(JSON, default=list)
    
    tenant: Mapped["Tenant"] = relationship("Tenant", back_populates="roles")
    users: Mapped[list["User"]] = relationship("User", back_populates="role")
