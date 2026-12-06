"""add task_id to dead_letter_job

Revision ID: 0024
Revises: 0023
Create Date: 2024-07-19 00:00:00.000000

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = '0024'
down_revision = '0023'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Add task_id column to dead_letter_jobs table
    op.add_column('dead_letter_jobs', sa.Column('task_id', postgresql.UUID(as_uuid=True), nullable=True))
    op.create_index('ix_dead_letter_jobs_task_id', 'dead_letter_jobs', ['task_id'])


def downgrade() -> None:
    op.drop_index('ix_dead_letter_jobs_task_id', table_name='dead_letter_jobs')
    op.drop_column('dead_letter_jobs', 'task_id')
