import uuid
from datetime import datetime
from sqlalchemy import String, Text, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import TenantBaseModel


class Tag(TenantBaseModel):
    __tablename__ = "tags"

    name: Mapped[str] = mapped_column(String, index=True)
    
    # Tag color for UI display (hex code or color name)
    color: Mapped[str | None] = mapped_column(String, nullable=True)
    
    # Optional description
    description: Mapped[str | None] = mapped_column(Text, nullable=True)


class CustomerTag(TenantBaseModel):
    __tablename__ = "customer_tags"

    customer_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("customers.id", ondelete="CASCADE"))
    tag_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tags.id", ondelete="CASCADE"))
