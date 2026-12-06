"""Add category field to products_services table

Revision ID: 0010
Revises: 0009
Create Date: 2026-07-17 14:55:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '0010'
down_revision = '0009'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Add category column to products_services table
    op.add_column('products_services', sa.Column('category', sa.String(length=255), nullable=True))
    op.create_index(op.f('ix_products_services_category'), 'products_services', ['category'], unique=False)


def downgrade() -> None:
    # Remove category column from products_services table
    op.drop_index(op.f('ix_products_services_category'), table_name='products_services')
    op.drop_column('products_services', 'category')
