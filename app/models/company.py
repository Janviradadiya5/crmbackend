import uuid
from sqlalchemy import String, Numeric, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.dialects.postgresql import JSONB

from app.db.base import TenantBaseModel

class Company(TenantBaseModel):
    __tablename__ = "companies"

    name: Mapped[str] = mapped_column(String, index=True)
    industry: Mapped[str] = mapped_column(String, nullable=False)
    website: Mapped[str | None] = mapped_column(String, nullable=True)
    email: Mapped[str | None] = mapped_column(String, nullable=True)
    phone: Mapped[str | None] = mapped_column(String, nullable=True)
    
    # JSONB address: {street, city, state, zip, country}
    address: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    
    annual_revenue: Mapped[float | None] = mapped_column(Numeric(15, 2), nullable=True)
    
    # The user who manages this company
    owner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    
    # Primary contact for the company
    primary_contact_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("contacts.id", ondelete="SET NULL"), nullable=True
    )

    # Relationships (to be added as modules are built):
    # customers: Mapped[list["Customer"]] = relationship(back_populates="company")
    # deals: Mapped[list["Deal"]] = relationship(back_populates="company")
    # contacts: Mapped[list["Contact"]] = relationship(back_populates="company")
