"""Make audit_logs.performed_by nullable

Revision ID: 0028
Revises: 0027
Create Date: 2026-07-19

audit_logs.performed_by was NOT NULL, but system-initiated actions
(automation rules, scheduler tasks, recurring invoice cloning) correctly
pass created_by=None now. The GenericRepository sets performed_by=created_by,
so any system action crashed with NotNullViolationError on audit_logs.

Fix: make performed_by nullable. An audit log row with created_by_system=True
and performed_by=NULL is unambiguous and self-documenting.
"""
from alembic import op

revision = "0028"
down_revision = "0027"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column(
        "audit_logs",
        "performed_by",
        nullable=True,
        existing_type=op.f("uuid"),
    )


def downgrade() -> None:
    # First remove any NULL values that were inserted under this migration
    # (set them to a sentinel — the zero UUID) before restoring NOT NULL.
    op.execute(
        "UPDATE audit_logs SET performed_by = '00000000-0000-0000-0000-000000000000' "
        "WHERE performed_by IS NULL"
    )
    op.alter_column(
        "audit_logs",
        "performed_by",
        nullable=False,
        existing_type=op.f("uuid"),
    )
