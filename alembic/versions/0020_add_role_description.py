"""Add description column to roles table

Revision ID: 0020
Revises: 0019
Create Date: 2026-07-18

The roles model has a description field but the initial migration did not include it.
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy import text

revision = '0020'
down_revision = '0019'
branch_labels = None
depends_on = None


def upgrade() -> None:
    conn = op.get_bind()
    exists = conn.execute(text(
        "SELECT EXISTS (SELECT 1 FROM information_schema.columns "
        "WHERE table_name='roles' AND column_name='description')"
    )).scalar()
    if not exists:
        op.add_column('roles', sa.Column('description', sa.String(255), nullable=True))


def downgrade() -> None:
    op.drop_column('roles', 'description')
