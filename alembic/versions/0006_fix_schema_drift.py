"""Fix schema drift between models and database

Revision ID: 0006_fix_schema_drift
Revises: 0005_fix_tenant_columns
Create Date: 2026-07-16

This migration fixes actual schema drift issues found between SQLAlchemy models
and the Alembic-migrated database schema:
- users: rename password_hash -> hashed_password, drop unused 2FA columns, add phone/is_online/token_valid_after
- tasks: add parent_task_id, recurrence_rule, and reminder fields
- line_items: rename total -> line_total
- dead_letter_jobs: rename task_name -> job_name
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision = '0006'
down_revision = '0005'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ── users table (CRITICAL - login broken) ───────────────────────────────────
    # Rename password_hash -> hashed_password
    op.alter_column('users', 'password_hash', new_column_name='hashed_password')
    
    # Drop unused 2FA columns (not in User model)
    op.drop_column('users', 'two_factor_enabled')
    op.drop_column('users', 'two_factor_secret')
    op.drop_column('users', 'last_login')
    
    # Add missing columns from User model
    op.add_column('users', sa.Column('phone', sa.String(20), nullable=True))
    op.add_column('users', sa.Column('is_online', sa.Boolean(), default=False, nullable=True))
    op.add_column('users', sa.Column('token_valid_after', sa.DateTime(timezone=True), nullable=True))

    # ── tasks table ─────────────────────────────────────────────────────────────
    # Add parent_task_id FK (self-referencing)
    op.add_column('tasks', sa.Column('parent_task_id', postgresql.UUID(as_uuid=True), nullable=True))
    op.create_foreign_key('fk_tasks_parent_task', 'tasks', 'tasks', ['parent_task_id'], ['id'], ondelete='CASCADE')
    
    # Add recurrence fields
    op.add_column('tasks', sa.Column('recurrence_rule', sa.String(), nullable=True))
    op.add_column('tasks', sa.Column('is_system_generated', sa.Boolean(), default=False, nullable=True))
    op.add_column('tasks', sa.Column('next_occurrence', sa.DateTime(timezone=True), nullable=True))
    op.add_column('tasks', sa.Column('recurrence_end_date', sa.DateTime(timezone=True), nullable=True))
    
    # Add reminder fields
    op.add_column('tasks', sa.Column('reminder_enabled', sa.Boolean(), default=False, nullable=True))
    op.add_column('tasks', sa.Column('reminder_minutes_before', sa.Integer(), nullable=True))
    op.add_column('tasks', sa.Column('reminder_sent', sa.Boolean(), default=False, nullable=True))

    # ── line_items table ───────────────────────────────────────────────────────
    # Rename total -> line_total (match LineItem model)
    op.alter_column('line_items', 'total', new_column_name='line_total')

    # ── dead_letter_jobs table ─────────────────────────────────────────────────
    # Rename task_name -> job_name (match DeadLetterJob model)
    op.alter_column('dead_letter_jobs', 'task_name', new_column_name='job_name')


def downgrade() -> None:
    # ── dead_letter_jobs table ─────────────────────────────────────────────────
    op.alter_column('dead_letter_jobs', 'job_name', new_column_name='task_name')

    # ── line_items table ───────────────────────────────────────────────────────
    op.alter_column('line_items', 'line_total', new_column_name='total')

    # ── tasks table ─────────────────────────────────────────────────────────────
    op.drop_column('tasks', 'reminder_sent')
    op.drop_column('tasks', 'reminder_minutes_before')
    op.drop_column('tasks', 'reminder_enabled')
    op.drop_column('tasks', 'recurrence_end_date')
    op.drop_column('tasks', 'next_occurrence')
    op.drop_column('tasks', 'is_system_generated')
    op.drop_column('tasks', 'recurrence_rule')
    op.drop_constraint('fk_tasks_parent_task', 'tasks', type_='foreignkey')
    op.drop_column('tasks', 'parent_task_id')

    # ── users table ───────────────────────────────────────────────────────────
    op.drop_column('users', 'token_valid_after')
    op.drop_column('users', 'is_online')
    op.drop_column('users', 'phone')
    op.add_column('users', sa.Column('last_login', sa.DateTime(timezone=True), nullable=True))
    op.add_column('users', sa.Column('two_factor_secret', sa.String(), nullable=True))
    op.add_column('users', sa.Column('two_factor_enabled', sa.Boolean(), default=False, nullable=True))
    op.alter_column('users', 'hashed_password', new_column_name='password_hash')
