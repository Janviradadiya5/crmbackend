import uuid
from sqlalchemy import String, Text, Numeric, Boolean, ForeignKey
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import TenantBaseModel


class Product(TenantBaseModel):
    __tablename__ = "products_services"

    name: Mapped[str] = mapped_column(String, index=True)

    # Product or Service
    type: Mapped[str] = mapped_column(String, default="Product")

    # Product category for organization
    category: Mapped[str | None] = mapped_column(String, nullable=True, index=True)

    # Optional catalog reference code — unique per tenant enforced in service layer
    sku: Mapped[str | None] = mapped_column(String, nullable=True, index=True)

    description: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Financial fields — Numeric for precision (never use Float for money)
    unit_price: Mapped[float] = mapped_column(Numeric(15, 2), default=0.0)
    tax_rate: Mapped[float] = mapped_column(Numeric(5, 4), default=0.0)  # e.g., 0.1800 = 18%

    # Inactive products cannot be added to new quotes
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
