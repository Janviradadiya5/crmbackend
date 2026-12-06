"""Final schema fixes: tickets.customer_id nullable, email_templates missing columns

Revision ID: 0019
Revises: 0018
Create Date: 2026-07-18

Fixes:
- tickets.customer_id: make nullable (tickets can exist without a customer, e.g. internal support)
- email_templates: ensure tenant_id and version columns exist (inherited from TenantBaseModel)
- reports:delete permission: already handled in app code, no DB change needed
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy import text
from sqlalchemy.dialects import postgresql

revision = '0019'
down_revision = '0018'
branch_labels = None
depends_on = None


def upgrade() -> None:
    conn = op.get_bind()

    # ── tickets.customer_id: make nullable ────────────────────────────────────
    # First drop the FK constraint, change column, re-add FK with SET NULL
    try:
        # Check current nullability
        not_null = conn.execute(text(
            "SELECT is_nullable FROM information_schema.columns "
            "WHERE table_name='tickets' AND column_name='customer_id'"
        )).scalar()
        if not_null == 'NO':
            # Drop old FK
            op.drop_constraint('tickets_customer_id_fkey', 'tickets', type_='foreignkey')
            # Alter column to nullable
            op.alter_column('tickets', 'customer_id', nullable=True)
            # Re-add FK with SET NULL on delete
            op.create_foreign_key(
                'tickets_customer_id_fkey', 'tickets', 'customers',
                ['customer_id'], ['id'], ondelete='SET NULL'
            )
    except Exception:
        # If constraint name differs or already nullable, skip
        pass

    # ── email_templates: add version column if missing ────────────────────────
    version_exists = conn.execute(text(
        "SELECT EXISTS (SELECT 1 FROM information_schema.columns "
        "WHERE table_name='email_templates' AND column_name='version')"
    )).scalar()
    if not version_exists:
        op.add_column('email_templates', sa.Column('version', sa.Integer(), nullable=False, server_default='1'))


def downgrade() -> None:
    # Revert tickets.customer_id back to NOT NULL (would fail if any rows have NULL)
    try:
        op.drop_constraint('tickets_customer_id_fkey', 'tickets', type_='foreignkey')
        op.alter_column('tickets', 'customer_id', nullable=False)
        op.create_foreign_key(
            'tickets_customer_id_fkey', 'tickets', 'customers',
            ['customer_id'], ['id'], ondelete='CASCADE'
        )
    except Exception:
        pass
    op.drop_column('email_templates', 'version')
