"""Backfill nullable columns introduced in 0032 to allow safe downgrades

Revision ID: 0033
Revises: 0032
Create Date: 2026-08-01

This migration fills NULL values and creates minimal placeholder rows
where necessary so that a future downgrade that re-applies NOT NULL
constraints will succeed.
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy import text


revision = "0033"
down_revision = "0032"
branch_labels = None
depends_on = None


def upgrade() -> None:
    conn = op.get_bind()

    # companies: industry
    conn.execute(text("UPDATE companies SET industry = 'Other' WHERE industry IS NULL"))

    # deals: expected_close_date
    conn.execute(text("UPDATE deals SET expected_close_date = CURRENT_DATE WHERE expected_close_date IS NULL"))

    # Ensure there is at least one company per tenant if deals reference none.
    # Insert a placeholder company for tenants that have deals but no companies.
    conn.execute(text("""
        INSERT INTO companies (id, tenant_id, name, industry, created_at, updated_at)
        SELECT gen_random_uuid(), d.tenant_id, 'Placeholder Company', 'Other', NOW(), NOW()
        FROM deals d
        WHERE d.company_id IS NULL
          AND NOT EXISTS (
            SELECT 1 FROM companies c WHERE c.tenant_id = d.tenant_id
          )
        GROUP BY d.tenant_id
    """))

    # Now attach deals to the first company for their tenant
    conn.execute(text("""
        UPDATE deals d
        SET company_id = (
            SELECT c.id FROM companies c
            WHERE c.tenant_id = d.tenant_id
            ORDER BY c.created_at
            LIMIT 1
        )
        WHERE d.company_id IS NULL
    """))

    # tasks: due_date, status, assigned_to, related_to_type, related_to_id
    conn.execute(text("UPDATE tasks SET due_date = NOW() WHERE due_date IS NULL"))
    conn.execute(text("UPDATE tasks SET status = 'Pending' WHERE status IS NULL"))

    # Ensure at least one user per tenant (create placeholder users where none exist)
    conn.execute(text("""
        INSERT INTO users (id, tenant_id, email, is_active, created_at, updated_at)
        SELECT gen_random_uuid(), t.id, ('placeholder+' || t.id::text || '@placeholder.local'), true, NOW(), NOW()
        FROM tenants t
        WHERE EXISTS (SELECT 1 FROM tasks tk WHERE tk.tenant_id = t.id AND tk.assigned_to IS NULL)
          AND NOT EXISTS (SELECT 1 FROM users u WHERE u.tenant_id = t.id)
    """))

    conn.execute(text("""
        UPDATE tasks t
        SET assigned_to = (
            SELECT u.id FROM users u
            WHERE u.tenant_id = t.tenant_id AND u.is_active = true
            ORDER BY u.created_at
            LIMIT 1
        )
        WHERE t.assigned_to IS NULL
    """))

    conn.execute(text("UPDATE tasks SET related_to_type = 'Lead' WHERE related_to_type IS NULL"))
    conn.execute(text("UPDATE tasks SET related_to_id = '00000000-0000-0000-0000-000000000000'::uuid WHERE related_to_id IS NULL"))

    # tickets: priority, status, customer_id
    conn.execute(text("UPDATE tickets SET priority = 'Medium' WHERE priority IS NULL"))
    conn.execute(text("UPDATE tickets SET status = 'Open' WHERE status IS NULL"))

    # Create placeholder customers for tenants that need them
    conn.execute(text("""
        INSERT INTO customers (id, tenant_id, first_name, last_name, email, created_at, updated_at)
        SELECT gen_random_uuid(), t.id, 'Placeholder', 'Customer', ('placeholder+' || t.id::text || '@placeholder.local'), NOW(), NOW()
        FROM tenants t
        WHERE EXISTS (SELECT 1 FROM tickets tk WHERE tk.tenant_id = t.id AND tk.customer_id IS NULL)
          AND NOT EXISTS (SELECT 1 FROM customers c WHERE c.tenant_id = t.id)
    """))

    conn.execute(text("""
        UPDATE tickets tk
        SET customer_id = (
            SELECT c.id FROM customers c
            WHERE c.tenant_id = tk.tenant_id
            ORDER BY c.created_at
            LIMIT 1
        )
        WHERE tk.customer_id IS NULL
    """))

    # quotations and invoices: valid_until / due_date
    conn.execute(text("UPDATE quotations SET valid_until = CURRENT_DATE + INTERVAL '30 days' WHERE valid_until IS NULL"))
    conn.execute(text("UPDATE invoices SET due_date = CURRENT_DATE + INTERVAL '30 days' WHERE due_date IS NULL"))

    # users: first_name / last_name
    conn.execute(text("UPDATE users SET first_name = 'Unknown' WHERE first_name IS NULL"))
    conn.execute(text("UPDATE users SET last_name = 'Unknown' WHERE last_name IS NULL"))


def downgrade() -> None:
    # No-op: this migration only backfills data to allow re-applying NOT NULL
    # constraints in earlier revisions. It is safe to leave data as-is on
    # downgrade.
    pass
