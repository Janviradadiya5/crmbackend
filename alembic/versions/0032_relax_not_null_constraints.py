"""relax not-null constraints for several columns

Revision ID: 0032_relax_not_null_constraints
Revises: 0031_enforce_mandatory_fields
Create Date: 2026-08-01 00:00:00.000000
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = '0032'
down_revision = '0031'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Make company.industry nullable
    op.alter_column(
        'companies',
        'industry',
        existing_type=sa.String(),
        nullable=True,
    )

    # Deals: expected_close_date and company_id -> nullable
    op.alter_column(
        'deals',
        'expected_close_date',
        existing_type=sa.Date(),
        nullable=True,
    )
    op.alter_column(
        'deals',
        'company_id',
        existing_type=postgresql.UUID(as_uuid=True),
        nullable=True,
    )

    # Tasks: due_date, assigned_to, related_to_type, related_to_id -> nullable
    op.alter_column(
        'tasks',
        'due_date',
        existing_type=sa.DateTime(timezone=True),
        nullable=True,
    )
    op.alter_column(
        'tasks',
        'assigned_to',
        existing_type=postgresql.UUID(as_uuid=True),
        nullable=True,
    )
    op.alter_column(
        'tasks',
        'related_to_type',
        existing_type=sa.String(),
        nullable=True,
    )
    op.alter_column(
        'tasks',
        'related_to_id',
        existing_type=postgresql.UUID(as_uuid=True),
        nullable=True,
    )


def downgrade() -> None:
    # Downgrade: revert nullable -> False. Note: this will fail if NULLs exist.
    op.alter_column(
        'tasks',
        'related_to_id',
        existing_type=postgresql.UUID(as_uuid=True),
        nullable=False,
    )
    op.alter_column(
        'tasks',
        'related_to_type',
        existing_type=sa.String(),
        nullable=False,
    )
    op.alter_column(
        'tasks',
        'assigned_to',
        existing_type=postgresql.UUID(as_uuid=True),
        nullable=False,
    )
    op.alter_column(
        'tasks',
        'due_date',
        existing_type=sa.DateTime(timezone=True),
        nullable=False,
    )

    op.alter_column(
        'deals',
        'company_id',
        existing_type=postgresql.UUID(as_uuid=True),
        nullable=False,
    )
    op.alter_column(
        'deals',
        'expected_close_date',
        existing_type=sa.Date(),
        nullable=False,
    )

    op.alter_column(
        'companies',
        'industry',
        existing_type=sa.String(),
        nullable=False,
    )
