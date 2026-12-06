"""Create scheduled_reports table for automated report generation

Revision ID: 0015
Revises: 0014
Create Date: 2026-07-17 16:00:00.000000

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision = '0015'
down_revision = '0014'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'scheduled_reports',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('tenant_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('name', sa.String(), nullable=False),
        sa.Column('report_type', sa.String(), nullable=False),
        sa.Column('schedule', sa.String(), nullable=False),
        sa.Column('recipients', sa.Text(), nullable=False),
        sa.Column('filters', sa.Text(), nullable=True),
        sa.Column('last_sent_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('next_send_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('is_active', sa.Boolean(), nullable=False, server_default='true'),
        sa.Column('created_by_user_id', postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('created_by', postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column('updated_by', postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column('is_deleted', sa.Boolean(), nullable=False, server_default='false'),
        sa.Column('deleted_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('deleted_by', postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column('version', sa.Integer(), nullable=False, server_default='1'),
        sa.ForeignKeyConstraint(['created_by_user_id'], ['users.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], ),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_scheduled_reports_name'), 'scheduled_reports', ['name'], unique=False)
    op.create_index(op.f('ix_scheduled_reports_report_type'), 'scheduled_reports', ['report_type'], unique=False)
    op.create_index(op.f('ix_scheduled_reports_next_send_at'), 'scheduled_reports', ['next_send_at'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_scheduled_reports_next_send_at'), table_name='scheduled_reports')
    op.drop_index(op.f('ix_scheduled_reports_report_type'), table_name='scheduled_reports')
    op.drop_index(op.f('ix_scheduled_reports_name'), table_name='scheduled_reports')
    op.drop_table('scheduled_reports')
