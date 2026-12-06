"""Add lost_reason tracking to leads and deals tables

Revision ID: 0008
Revises: 0007
Create Date: 2026-07-17 14:45:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '0008'
down_revision = '0007'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Add lost_reason to leads table
    op.add_column('leads', sa.Column('lost_reason', sa.String(length=255), nullable=True))
    
    # Add lost_reason to deals table
    op.add_column('deals', sa.Column('lost_reason', sa.String(length=255), nullable=True))


def downgrade() -> None:
    # Remove lost_reason from deals table
    op.drop_column('deals', 'lost_reason')
    
    # Remove lost_reason from leads table
    op.drop_column('leads', 'lost_reason')
