"""Add 2FA and token invalidation fields to users table

Revision ID: 0007
Revises: 0006
Create Date: 2026-07-17 14:27:00.000000

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = '0007'
down_revision = '0006'
branch_labels = None
depends_on = None


def upgrade() -> None:
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    columns = [col['name'] for col in inspector.get_columns('users')]
    
    # Handle 2FA columns - rename if they exist as totp_*, add if they don't exist
    if 'totp_enabled' in columns:
        op.alter_column('users', 'totp_enabled', new_column_name='two_factor_enabled')
    elif 'two_factor_enabled' not in columns:
        op.add_column('users', sa.Column('two_factor_enabled', sa.Boolean(), nullable=False, server_default='false'))
    
    if 'totp_secret' in columns:
        op.alter_column('users', 'totp_secret', new_column_name='two_factor_secret')
    elif 'two_factor_secret' not in columns:
        op.add_column('users', sa.Column('two_factor_secret', sa.String(length=255), nullable=True))
    
    # Add token invalidation field if it doesn't exist
    if 'token_valid_after' not in columns:
        op.add_column('users', sa.Column('token_valid_after', sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    # Remove token invalidation field
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    columns = [col['name'] for col in inspector.get_columns('users')]
    if 'token_valid_after' in columns:
        op.drop_column('users', 'token_valid_after')
    
    # 2FA fields are part of initial schema, don't remove them in downgrade
