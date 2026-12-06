"""Add recurring invoice fields to invoices table

Revision ID: 0012
Revises: 0011
Create Date: 2026-07-17 15:10:00.000000

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision = '0012'
down_revision = '0011'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Add recurrence_rule field to invoices table
    op.add_column('invoices', sa.Column('recurrence_rule', sa.String(length=50), nullable=True))
    
    # Add parent_invoice_id field for tracking recurring invoice chains
    op.add_column('invoices', sa.Column('parent_invoice_id', postgresql.UUID(as_uuid=True), nullable=True))
    op.create_foreign_key('fk_invoices_parent_invoice_id_invoices', 'invoices', 'invoices', ['parent_invoice_id'], ['id'], ondelete='SET NULL')


def downgrade() -> None:
    # Remove parent_invoice_id field
    op.drop_constraint('fk_invoices_parent_invoice_id_invoices', 'invoices', type_='foreignkey')
    op.drop_column('invoices', 'parent_invoice_id')
    
    # Remove recurrence_rule field
    op.drop_column('invoices', 'recurrence_rule')
