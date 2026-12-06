import uuid
from sqlalchemy import String, Text, Boolean, Integer
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import TenantBaseModel


class AutomationRule(TenantBaseModel):
    __tablename__ = "automation_rules"

    name: Mapped[str] = mapped_column(String, index=True)

    # Trigger event that fires this rule
    # e.g. "lead_created", "deal_stage_changed", "invoice_sent"
    trigger_event: Mapped[str] = mapped_column(String, index=True)

    # Optional JSON conditions to match against trigger payload
    # e.g. {"priority": "High"} or {"stage": "Won"}
    conditions: Mapped[dict] = mapped_column(JSONB, default={})

    # List of actions to perform
    # e.g. [{"type": "send_email", "template": "welcome", "to_field": "customer_email"}]
    # Action types: send_email | create_task | notify_manager
    actions: Mapped[list] = mapped_column(JSONB, default=[])

    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
