"""Add created_by_system to contacts, invitations, tags, customer_tags

Revision ID: 0027
Revises: 0026
Create Date: 2026-07-19

Migration 0026 covered all tables from 0001 and 0002 but missed four tables
that were created by later migrations and also predate the created_by_system
column addition to BaseModel/TenantBaseModel:

  - contacts        (added by 0009)
  - invitations     (added by 0011)
  - tags            (added by 0016)
  - customer_tags   (added by 0016)

After this migration, ALL tables inheriting BaseModel/TenantBaseModel will
have created_by_system. Verify with:

  SELECT table_name
  FROM information_schema.tables
  WHERE table_schema = 'public'
    AND table_name != 'alembic_version'
    AND table_name NOT IN (
      SELECT table_name FROM information_schema.columns
      WHERE column_name = 'created_by_system'
    );

This query must return ZERO rows after `alembic upgrade head`.
"""
from alembic import op
import sqlalchemy as sa

revision = "0027"
down_revision = "0026"
branch_labels = None
depends_on = None

# Tables missing created_by_system after migration 0026
_MISSED_TABLES = [
    "contacts",
    "invitations",
    "tags",
    "customer_tags",
]


def upgrade() -> None:
    for table in _MISSED_TABLES:
        # Use IF NOT EXISTS guard so the migration is safe to re-run
        # (e.g. if a dev added it manually or a partial run left one table done)
        op.execute(f"""
            DO $$
            BEGIN
                IF NOT EXISTS (
                    SELECT 1 FROM information_schema.columns
                    WHERE table_name = '{table}'
                      AND column_name = 'created_by_system'
                ) THEN
                    ALTER TABLE {table}
                    ADD COLUMN created_by_system BOOLEAN NOT NULL DEFAULT false;
                END IF;
            END $$;
        """)


def downgrade() -> None:
    for table in _MISSED_TABLES:
        op.execute(f"""
            DO $$
            BEGIN
                IF EXISTS (
                    SELECT 1 FROM information_schema.columns
                    WHERE table_name = '{table}'
                      AND column_name = 'created_by_system'
                ) THEN
                    ALTER TABLE {table} DROP COLUMN created_by_system;
                END IF;
            END $$;
        """)
