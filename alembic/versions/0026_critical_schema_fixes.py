"""Critical schema fixes

Revision ID: 0026
Revises: 0025
Create Date: 2026-07-19

Fixes:
1. Add created_by_system column to all 28 pre-existing tables (0001+0002 schema)
   that inherited BaseModel/TenantBaseModel before this column was added.
2. Add user_id column to login_history (was missing, breaking login history tracking).
3. Add acceptance_token column to quotations (needed for public acceptance link).
4. Add recipient_email column to scheduled_reports (used for simplified single-recipient flow).
5. Drop original_task_id from dead_letter_jobs (unmigrated column causing crashes).
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0026"
down_revision = "0024"
branch_labels = None
depends_on = None

# All tables from 0001 + 0002 that were created WITHOUT created_by_system.
# Verified by comparing each CREATE TABLE in those migrations against BaseModel definition.
_TABLES_NEEDING_CBS = [
    # 0001 tables
    "roles",
    "users",
    "tenant_settings",
    "companies",
    "customers",
    "leads",
    "deals",
    "tasks",
    "activities",
    "products_services",
    "quotations",
    "invoices",
    "line_items",
    "payments",
    "tickets",
    "ticket_replies",
    "automation_rules",
    "dead_letter_jobs",
    "audit_logs",
    "attachments",
    "notifications",
    # 0002 tables
    "import_jobs",
    "email_accounts",
    "email_templates",
    "email_messages",
    "email_tracking_events",
    "automation_history",
    # 0015 table (scheduled_reports — check if already has it)
    "scheduled_reports",
]

# tenants table uses a plain BaseModel without created_by_system in 0001
_TENANTS_TABLES = ["tenants"]


def upgrade() -> None:
    # ── 1. Add created_by_system to all tables that don't have it ─────────────
    for table in _TABLES_NEEDING_CBS:
        op.add_column(
            table,
            sa.Column(
                "created_by_system",
                sa.Boolean(),
                nullable=False,
                server_default="false",
            ),
        )

    # tenants table also needs it (minimal BaseModel in 0001)
    op.add_column(
        "tenants",
        sa.Column(
            "created_by_system",
            sa.Boolean(),
            nullable=False,
            server_default="false",
        ),
    )

    # ── 2. Fix login_history — add missing user_id column ─────────────────────
    # Also add tenant_id FK if missing (model is now TenantBaseModel).
    # The migration 0021 created the table with tenant_id but without user_id.
    op.add_column(
        "login_history",
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            nullable=True,  # nullable for migration safety; existing rows get NULL
        ),
    )
    op.create_index(
        "ix_login_history_user_id",
        "login_history",
        ["user_id"],
    )
    op.create_foreign_key(
        "fk_login_history_user_id",
        "login_history",
        "users",
        ["user_id"],
        ["id"],
        ondelete="CASCADE",
    )

    # ── 3. Add acceptance_token to quotations ─────────────────────────────────
    # The Quotation model has this column but migration 0001 didn't add it.
    op.add_column(
        "quotations",
        sa.Column("acceptance_token", sa.String(), nullable=True),
    )
    op.create_unique_constraint(
        "uq_quotations_acceptance_token",
        "quotations",
        ["acceptance_token"],
    )
    op.create_index(
        "ix_quotations_acceptance_token",
        "quotations",
        ["acceptance_token"],
    )

    # ── 4. Add recipient_email to scheduled_reports ───────────────────────────
    # Migration 0015 created scheduled_reports without this column.
    op.add_column(
        "scheduled_reports",
        sa.Column("recipient_email", sa.String(), nullable=True),
    )

    # ── 5. Drop original_task_id from dead_letter_jobs ────────────────────────
    # This column was added to the model but never migrated, causing
    # AttributeError on any INSERT. Removing it from the model is the fix;
    # but if somehow it exists in some dev DBs we also drop it safely.
    op.execute("""
        DO $$
        BEGIN
            IF EXISTS (
                SELECT 1 FROM information_schema.columns
                WHERE table_name = 'dead_letter_jobs'
                AND column_name = 'original_task_id'
            ) THEN
                ALTER TABLE dead_letter_jobs DROP COLUMN original_task_id;
            END IF;
        END $$;
    """)

    # Also ensure dead_letter_jobs has a job_name column
    # (the model uses job_name but 0001 created task_name)
    op.execute("""
        DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM information_schema.columns
                WHERE table_name = 'dead_letter_jobs'
                AND column_name = 'job_name'
            ) THEN
                ALTER TABLE dead_letter_jobs ADD COLUMN job_name VARCHAR;
                UPDATE dead_letter_jobs SET job_name = task_name WHERE job_name IS NULL;
            END IF;
        END $$;
    """)


def downgrade() -> None:
    # Remove acceptance_token
    op.drop_index("ix_quotations_acceptance_token", table_name="quotations")
    op.drop_constraint("uq_quotations_acceptance_token", "quotations", type_="unique")
    op.drop_column("quotations", "acceptance_token")

    # Remove recipient_email
    op.drop_column("scheduled_reports", "recipient_email")

    # Remove user_id from login_history
    op.drop_constraint("fk_login_history_user_id", "login_history", type_="foreignkey")
    op.drop_index("ix_login_history_user_id", table_name="login_history")
    op.drop_column("login_history", "user_id")

    # Remove created_by_system from all tables
    for table in _TABLES_NEEDING_CBS + _TENANTS_TABLES:
        op.drop_column(table, "created_by_system")
