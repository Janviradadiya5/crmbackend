"""Add user profile fields (profile picture, email signature, online status)

Revision ID: 0017
Revises: 0016
Create Date: 2026-07-17 17:00:00.000000

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy import text


# revision identifiers, used by Alembic.
revision = '0017'
down_revision = '0016'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Check if columns exist before adding them
    conn = op.get_bind()
    
    # Check is_online
    is_online_exists = conn.execute(text(
        "SELECT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name = 'users' AND column_name = 'is_online')"
    )).scalar()
    if not is_online_exists:
        op.add_column('users', sa.Column('is_online', sa.Boolean(), nullable=False, server_default='false'))
    
    # Check profile_picture_url
    profile_pic_exists = conn.execute(text(
        "SELECT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name = 'users' AND column_name = 'profile_picture_url')"
    )).scalar()
    if not profile_pic_exists:
        op.add_column('users', sa.Column('profile_picture_url', sa.String(500), nullable=True))
    
    # Check email_signature
    email_sig_exists = conn.execute(text(
        "SELECT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name = 'users' AND column_name = 'email_signature')"
    )).scalar()
    if not email_sig_exists:
        op.add_column('users', sa.Column('email_signature', sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column('users', 'email_signature')
    op.drop_column('users', 'profile_picture_url')
    op.drop_column('users', 'is_online')
