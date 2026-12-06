"""Add unique constraints for document numbers

Revision ID: 0004_add_unique_constraints_document_numbers
Revises: 0003_add_deal_id_to_invoice
Create Date: 2026-07-15 14:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '0004'
down_revision = '0003'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Add unique constraint for invoices
    op.create_unique_constraint(
        'uq_invoice_tenant_number',
        'invoices',
        ['tenant_id', 'invoice_number']
    )
    
    # Add unique constraint for quotations
    op.create_unique_constraint(
        'uq_quotation_tenant_number',
        'quotations',
        ['tenant_id', 'quote_number']
    )
    
    # Add unique constraint for tickets
    op.create_unique_constraint(
        'uq_ticket_tenant_number',
        'tickets',
        ['tenant_id', 'ticket_number']
    )


def downgrade() -> None:
    # Remove unique constraints
    op.drop_constraint('uq_ticket_tenant_number', 'tickets', type_='unique')
    op.drop_constraint('uq_quotation_tenant_number', 'quotations', type_='unique')
    op.drop_constraint('uq_invoice_tenant_number', 'invoices', type_='unique')
