"""Add aging tracker fields to leads and deals

Revision ID: 0014
Revises: 0013
Create Date: 2026-07-17 15:30:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '0014'
down_revision = '0013'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Add status_changed_at to leads table
    op.add_column('leads', sa.Column('status_changed_at', sa.DateTime(timezone=True), nullable=True))
    op.create_index(op.f('ix_leads_status_changed_at'), 'leads', ['status_changed_at'], unique=False)
    
    # Add stage_changed_at to deals table
    op.add_column('deals', sa.Column('stage_changed_at', sa.DateTime(timezone=True), nullable=True))
    op.create_index(op.f('ix_deals_stage_changed_at'), 'deals', ['stage_changed_at'], unique=False)


def downgrade() -> None:
    # Remove stage_changed_at from deals
    op.drop_index(op.f('ix_deals_stage_changed_at'), table_name='deals')
    op.drop_column('deals', 'stage_changed_at')
    
    # Remove status_changed_at from leads
    op.drop_index(op.f('ix_leads_status_changed_at'), table_name='leads')
    op.drop_column('leads', 'status_changed_at')
