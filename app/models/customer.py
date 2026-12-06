import uuid
from sqlalchemy import String, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.dialects.postgresql import JSONB, ARRAY

from app.db.base import TenantBaseModel

class Customer(TenantBaseModel):
    __tablename__ = "customers"

    first_name: Mapped[str] = mapped_column(String)
    last_name: Mapped[str] = mapped_column(String, nullable=False)
    email: Mapped[str] = mapped_column(String, index=True, nullable=False)
    phone: Mapped[str | None] = mapped_column(String, nullable=True)
    
    company_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("companies.id", ondelete="SET NULL"), nullable=True)
    job_title: Mapped[str | None] = mapped_column(String, nullable=True)
    
    # JSONB address: {street, city, state, zip, country}
    address: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    
    # The user who manages this customer
    owner_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    
    status: Mapped[str] = mapped_column(String, default="Active")  # Active, Inactive

    # Relationships (to be added later):
    # company: Mapped["Company"] = relationship(back_populates="customers")
    # deals: Mapped[list["Deal"]] = relationship(back_populates="customer")
    # invoices: Mapped[list["Invoice"]] = relationship(back_populates="customer")
    # tickets: Mapped[list["Ticket"]] = relationship(back_populates="customer")
