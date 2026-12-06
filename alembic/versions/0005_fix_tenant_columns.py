"""Fix tenant table columns to match Tenant model

Revision ID: 0005_fix_tenant_columns
Revises: 0004_unique_doc_numbers
Create Date: 2026-07-16

This migration adds missing columns to the tenants table to match the
Tenant model (which inherits from BaseModel) and removes the stripe_customer_id
column that exists in the table but not in the model.
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision = '0005'
down_revision = '0004'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Add missing columns from BaseModel
    op.add_column('tenants', sa.Column('domain', sa.String(255), nullable=True))
    op.add_column('tenants', sa.Column('created_by', postgresql.UUID(as_uuid=True), nullable=True))
    op.add_column('tenants', sa.Column('updated_by', postgresql.UUID(as_uuid=True), nullable=True))
    op.add_column('tenants', sa.Column('is_deleted', sa.Boolean(), default=False, nullable=True))
    op.add_column('tenants', sa.Column('deleted_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('tenants', sa.Column('deleted_by', postgresql.UUID(as_uuid=True), nullable=True))
    op.add_column('tenants', sa.Column('version', sa.Integer(), default=1, nullable=True))
    
    # Create unique constraint on domain
    op.create_unique_constraint('uq_tenant_domain', 'tenants', ['domain'])
    
    # Drop stripe_customer_id column (not in model)
    op.drop_column('tenants', 'stripe_customer_id')


def downgrade() -> None:
    # Reverse the changes
    op.add_column('tenants', sa.Column('stripe_customer_id', sa.String(), nullable=True))
    op.drop_constraint('uq_tenant_domain', 'tenants', type_='unique')
    op.drop_column('tenants', 'version')
    op.drop_column('tenants', 'deleted_by')
    op.drop_column('tenants', 'deleted_at')
    op.drop_column('tenants', 'is_deleted')
    op.drop_column('tenants', 'updated_by')
    op.drop_column('tenants', 'created_by')
    op.drop_column('tenants', 'domain')
