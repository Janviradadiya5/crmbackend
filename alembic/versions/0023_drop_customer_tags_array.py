"""drop customer tags array

Revision ID: 0023
Revises: 0022
Create Date: 2024-07-19 00:00:00.000000

"""
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = '0023'
down_revision = '0022'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Drop the tags column from customers table
    op.drop_column('customers', 'tags')


def downgrade() -> None:
    # Add back the tags column (as array of strings)
    op.add_column('customers', sa.Column('tags', sa.ARRAY(sa.String()), nullable=False, server_default='{}'))
