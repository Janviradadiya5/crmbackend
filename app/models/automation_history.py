import uuid
from sqlalchemy import String, Text, Boolean, Integer, JSON, ForeignKey
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import TenantBaseModel

class AutomationHistory(TenantBaseModel):
    __tablename__ = "automation_history"

    rule_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("automation_rules.id", ondelete="CASCADE"), index=True)
    
    # What caused it to run
    trigger_event: Mapped[str] = mapped_column(String)
    trigger_payload: Mapped[dict] = mapped_column(JSONB, default={})
    
    # Success, Failed, Partial
    status: Mapped[str] = mapped_column(String, index=True)
    
    # Error messages or execution logs
    logs: Mapped[list] = mapped_column(JSONB, default=[])
    
    # How long it took (ms)
    execution_time_ms: Mapped[int] = mapped_column(Integer, default=0)
