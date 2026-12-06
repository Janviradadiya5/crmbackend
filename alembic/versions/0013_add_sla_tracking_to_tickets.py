"""Add SLA tracking fields to tickets table

Revision ID: 0013
Revises: 0012
Create Date: 2026-07-17 15:15:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '0013'
down_revision = '0012'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Add sla_due_date field to tickets table
    op.add_column('tickets', sa.Column('sla_due_date', sa.DateTime(timezone=True), nullable=True))
    op.create_index(op.f('ix_tickets_sla_due_date'), 'tickets', ['sla_due_date'], unique=False)
    
    # Add sla_breached field to tickets table
    op.add_column('tickets', sa.Column('sla_breached', sa.Boolean(), nullable=False, server_default='false'))
    op.create_index(op.f('ix_tickets_sla_breached'), 'tickets', ['sla_breached'], unique=False)


def downgrade() -> None:
    # Remove sla_breached field
    op.drop_index(op.f('ix_tickets_sla_breached'), table_name='tickets')
    op.drop_column('tickets', 'sla_breached')
    
    # Remove sla_due_date field
    op.drop_index(op.f('ix_tickets_sla_due_date'), table_name='tickets')
    op.drop_column('tickets', 'sla_due_date')
