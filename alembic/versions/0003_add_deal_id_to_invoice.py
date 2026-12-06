"""Add deal_id to invoices table

Revision ID: 0003_add_deal_id_to_invoice
Revises: 0002_final_modules
Create Date: 2026-07-15 13:00:00.000000

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = '0003'
down_revision = '0002'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Add deal_id column to invoices table
    op.add_column('invoices', 
        sa.Column('deal_id', postgresql.UUID(as_uuid=True), nullable=True)
    )
    
    # Add foreign key constraint
    op.create_foreign_key(
        'fk_invoices_deal_id', 
        'invoices', 'deals', 
        ['deal_id'], ['id'],
        ondelete='SET NULL'
    )
    
    # Add index for deal_id
    op.create_index(op.f('ix_invoices_deal_id'), 'invoices', ['deal_id'], unique=False)


def downgrade() -> None:
    # Remove index
    op.drop_index(op.f('ix_invoices_deal_id'), table_name='invoices')
    
    # Remove foreign key constraint
    op.drop_constraint('fk_invoices_deal_id', 'invoices', type_='foreignkey')
    
    # Remove column
    op.drop_column('invoices', 'deal_id')
