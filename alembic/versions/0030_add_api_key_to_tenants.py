"""Add api_key to tenants table

Revision ID: 0030
Revises: 0029
Create Date: 2026-07-29

Add api_key column to tenants table for public webhook authentication.
This allows website forms to submit leads without user authentication.
"""
from alembic import op
import sqlalchemy as sa

revision = "0030"
down_revision = "0029"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Add api_key column to tenants table
    op.add_column(
        "tenants",
        sa.Column("api_key", sa.String(64), nullable=True, unique=True),
    )
    
    # Create index on api_key for faster lookups during webhook validation
    op.create_index(
        "ix_tenants_api_key",
        "tenants",
        ["api_key"],
    )
    
    # Generate API keys for existing tenants that don't have one
    import secrets
    from sqlalchemy import text
    
    connection = op.get_bind()
    
    # Get all tenants without api_key
    result = connection.execute(
        text("SELECT id FROM tenants WHERE api_key IS NULL")
    )
    
    for row in result:
        tenant_id = row[0]
        api_key = secrets.token_urlsafe(32)
        connection.execute(
            text("UPDATE tenants SET api_key = :api_key WHERE id = :tenant_id"),
            {"api_key": api_key, "tenant_id": tenant_id}
        )


def downgrade() -> None:
    op.drop_index("ix_tenants_api_key", table_name="tenants")
    op.drop_column("tenants", "api_key")
