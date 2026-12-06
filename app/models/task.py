import uuid
from datetime import datetime
from sqlalchemy import String, Text, DateTime, ForeignKey
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import TenantBaseModel


class Task(TenantBaseModel):
    __tablename__ = "tasks"

    title: Mapped[str] = mapped_column(String, index=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    due_date: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)

    # Low, Medium, High, Urgent
    priority: Mapped[str] = mapped_column(String, default="Medium", index=True)

    # Pending, In Progress, Completed
    status: Mapped[str] = mapped_column(String, default="Pending", index=True)

    assigned_to: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=False)

    # Polymorphic Relation — Lead, Customer, Deal.
    # No DB-level FK constraint: one column must point to 3 different tables.
    # Referential integrity is enforced in task_service._validate_polymorphic_relation().
    related_to_type: Mapped[str] = mapped_column(String, nullable=False, index=True)
    related_to_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)

    # Subtasks — self-referencing FK
    parent_task_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tasks.id", ondelete="CASCADE"), nullable=True
    )

    # Recurrence — e.g., "daily", "weekly", "monthly". Execution via TaskIQ (Phase 12).
    recurrence_rule: Mapped[str | None] = mapped_column(String, nullable=True)
