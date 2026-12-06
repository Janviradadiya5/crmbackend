import uuid
from sqlalchemy import String, Text, Integer
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import TenantBaseModel


class DeadLetterJob(TenantBaseModel):
    """
    Stores failed TaskIQ jobs after all retries are exhausted.
    Provides a recoverable audit trail for admins.
    """
    __tablename__ = "dead_letter_jobs"

    job_name: Mapped[str] = mapped_column(String, index=True)
    payload: Mapped[dict] = mapped_column(JSONB, default={})
    error_message: Mapped[str] = mapped_column(Text)
    retry_count: Mapped[int] = mapped_column(Integer, default=0)
    
    # Reference to the original failed task for traceability (migrated in 0024)
    task_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True, index=True)
    # original_task_id intentionally removed — was never migrated, caused AttributeError on INSERT.
    # Use task_id for all traceability references.
