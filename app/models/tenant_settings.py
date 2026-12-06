"""
TenantSettings Model
Per-tenant configuration: branding, currency, timezone, SMTP overrides.
"""
from sqlalchemy import String, Numeric
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import TenantBaseModel


class TenantSettings(TenantBaseModel):
    __tablename__ = "tenant_settings"

    company_name: Mapped[str | None] = mapped_column(String, nullable=True)
    currency: Mapped[str] = mapped_column(String, default="USD")
    timezone: Mapped[str] = mapped_column(String, default="UTC")

    # Default tax rate applied to new quotations/invoices (e.g., 0.18 = 18%)
    tax_rate: Mapped[float] = mapped_column(Numeric(5, 4), default=0.0)

    # Default lead assignment rules (JSONB: {"strategy": "round_robin", "user_ids": [...]})
    lead_assignment_rules: Mapped[dict | None] = mapped_column(JSONB, nullable=True)

    # SMTP override per tenant (overrides global SMTP config)
    smtp_config: Mapped[dict | None] = mapped_column(JSONB, nullable=True)

    # Branding: logo_url, primary_color, etc.
    branding: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
