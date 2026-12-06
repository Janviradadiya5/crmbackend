"""Add missing columns: email_messages.body_html, tenant_settings.tax_rate, tenant_settings.lead_assignment_rules

Revision ID: 0018
Revises: 0017
Create Date: 2026-07-18

Fixes:
- email_messages.body_html: EmailService assigns body_html but the column was missing
- tenant_settings.tax_rate: feature.md Module 16 specifies per-tenant default tax rate
- tenant_settings.lead_assignment_rules: per-tenant round-robin lead assignment config
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy import text
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision = '0018'
down_revision = '0017'
branch_labels = None
depends_on = None


def upgrade() -> None:
    conn = op.get_bind()

    # ── email_messages.body_html ──────────────────────────────────────────────
    body_html_exists = conn.execute(text(
        "SELECT EXISTS ("
        "  SELECT 1 FROM information_schema.columns"
        "  WHERE table_name = 'email_messages' AND column_name = 'body_html'"
        ")"
    )).scalar()
    if not body_html_exists:
        op.add_column(
            'email_messages',
            sa.Column('body_html', sa.Text(), nullable=True)
        )

    # ── tenant_settings.tax_rate ──────────────────────────────────────────────
    tax_rate_exists = conn.execute(text(
        "SELECT EXISTS ("
        "  SELECT 1 FROM information_schema.columns"
        "  WHERE table_name = 'tenant_settings' AND column_name = 'tax_rate'"
        ")"
    )).scalar()
    if not tax_rate_exists:
        op.add_column(
            'tenant_settings',
            sa.Column(
                'tax_rate',
                sa.Numeric(precision=5, scale=4),
                nullable=False,
                server_default='0.0'
            )
        )

    # ── tenant_settings.lead_assignment_rules ─────────────────────────────────
    lar_exists = conn.execute(text(
        "SELECT EXISTS ("
        "  SELECT 1 FROM information_schema.columns"
        "  WHERE table_name = 'tenant_settings' AND column_name = 'lead_assignment_rules'"
        ")"
    )).scalar()
    if not lar_exists:
        op.add_column(
            'tenant_settings',
            sa.Column(
                'lead_assignment_rules',
                postgresql.JSONB(astext_type=sa.Text()),
                nullable=True
            )
        )


def downgrade() -> None:
    op.drop_column('tenant_settings', 'lead_assignment_rules')
    op.drop_column('tenant_settings', 'tax_rate')
    op.drop_column('email_messages', 'body_html')
