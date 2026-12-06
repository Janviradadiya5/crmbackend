"""Enforce mandatory fields on all 10 CRM forms

Revision ID: 0031
Revises: 0030
Create Date: 2026-07-31

This migration tightens NOT NULL constraints to match the business rules
agreed by the user:

  leads       - last_name NOT NULL
  contacts    - last_name NOT NULL, email NOT NULL
  companies   - industry NOT NULL
  customers   - last_name NOT NULL, email NOT NULL
  deals       - expected_close_date NOT NULL, company_id NOT NULL, amount NOT NULL, stage NOT NULL
  tasks       - due_date NOT NULL, assigned_to NOT NULL,
                related_to_type NOT NULL, related_to_id NOT NULL, status NOT NULL
  tickets     - customer_id NOT NULL, priority NOT NULL, status NOT NULL
  quotations  - valid_until NOT NULL
  invoices    - due_date NOT NULL
  users       - first_name NOT NULL, last_name NOT NULL

Strategy:
  1. Fill any existing NULL values with safe fallback strings so the
     ALTER TABLE … SET NOT NULL does not fail on existing rows.
  2. Alter each column to NOT NULL.

Downgrade restores every column back to nullable.
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy import text


revision = "0031"
down_revision = "0030"
branch_labels = None
depends_on = None


def upgrade() -> None:
    conn = op.get_bind()

    # ------------------------------------------------------------------
    # 1.  Fill NULL values with safe fallback data BEFORE adding constraints
    # ------------------------------------------------------------------

    # leads
    conn.execute(text("UPDATE leads SET last_name = 'Unknown' WHERE last_name IS NULL"))

    # contacts
    conn.execute(text("UPDATE contacts SET last_name = 'Unknown' WHERE last_name IS NULL"))
    conn.execute(text("UPDATE contacts SET email = 'unknown@placeholder.local' WHERE email IS NULL"))

    # companies
    conn.execute(text("UPDATE companies SET industry = 'Other' WHERE industry IS NULL"))

    # customers
    conn.execute(text("UPDATE customers SET last_name = 'Unknown' WHERE last_name IS NULL"))
    conn.execute(text("UPDATE customers SET email = 'unknown@placeholder.local' WHERE email IS NULL"))

    # deals
    conn.execute(text(
        "UPDATE deals SET expected_close_date = CURRENT_DATE "
        "WHERE expected_close_date IS NULL"
    ))
    conn.execute(text(
        "UPDATE deals SET amount = 0.0 WHERE amount IS NULL"
    ))
    conn.execute(text(
        "UPDATE deals SET stage = 'New' WHERE stage IS NULL"
    ))
    # Resolve deals without a company_id:  attach them to the first
    # company in the same tenant (if one exists).
    conn.execute(text("""
        UPDATE deals d
        SET company_id = (
            SELECT c.id FROM companies c
            WHERE c.tenant_id = d.tenant_id
            ORDER BY c.created_at
            LIMIT 1
        )
        WHERE d.company_id IS NULL
          AND EXISTS (
            SELECT 1 FROM companies c WHERE c.tenant_id = d.tenant_id
          )
    """))
    # Any deals that still have no company_id (tenant has zero companies)
    # cannot be constrained yet — we leave them nullable for now and let
    # the application enforce the rule on new writes only.
    remaining_null = conn.execute(
        text("SELECT COUNT(*) FROM deals WHERE company_id IS NULL")
    ).scalar()

    # tasks
    conn.execute(text(
        "UPDATE tasks SET due_date = NOW() WHERE due_date IS NULL"
    ))
    conn.execute(text(
        "UPDATE tasks SET status = 'Pending' WHERE status IS NULL"
    ))
    # assigned_to: point to first superadmin in tenant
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
    conn.execute(text(
        "UPDATE tasks SET related_to_type = 'Lead' WHERE related_to_type IS NULL"
    ))
    # For related_to_id use a stable placeholder UUID (nil UUID)
    conn.execute(text(
        "UPDATE tasks SET related_to_id = '00000000-0000-0000-0000-000000000000'::uuid "
        "WHERE related_to_id IS NULL"
    ))

    # tickets
    conn.execute(text(
        "UPDATE tickets SET priority = 'Medium' WHERE priority IS NULL"
    ))
    conn.execute(text(
        "UPDATE tickets SET status = 'Open' WHERE status IS NULL"
    ))
    # customer_id: attach to first customer in tenant
    conn.execute(text("""
        UPDATE tickets tk
        SET customer_id = (
            SELECT cu.id FROM customers cu
            WHERE cu.tenant_id = tk.tenant_id
            ORDER BY cu.created_at
            LIMIT 1
        )
        WHERE tk.customer_id IS NULL
          AND EXISTS (
            SELECT 1 FROM customers cu WHERE cu.tenant_id = tk.tenant_id
          )
    """))

    # quotations
    conn.execute(text(
        "UPDATE quotations SET valid_until = CURRENT_DATE + INTERVAL '30 days' "
        "WHERE valid_until IS NULL"
    ))

    # invoices
    conn.execute(text(
        "UPDATE invoices SET due_date = CURRENT_DATE + INTERVAL '30 days' "
        "WHERE due_date IS NULL"
    ))

    # users
    conn.execute(text("UPDATE users SET first_name = 'Unknown' WHERE first_name IS NULL"))
    conn.execute(text("UPDATE users SET last_name = 'Unknown' WHERE last_name IS NULL"))

    # ------------------------------------------------------------------
    # 2.  Apply NOT NULL constraints
    # ------------------------------------------------------------------

    # leads
    op.alter_column("leads", "last_name", nullable=False)

    # contacts
    op.alter_column("contacts", "last_name", nullable=False)
    op.alter_column("contacts", "email", nullable=False)
    op.alter_column("contacts", "company_id", nullable=True)

    # companies
    op.alter_column("companies", "industry", nullable=False)

    # customers
    op.alter_column("customers", "last_name", nullable=False)
    op.alter_column("customers", "email", nullable=False)

    # deals
    op.alter_column("deals", "expected_close_date", nullable=False)
    op.alter_column("deals", "amount", nullable=False)
    op.alter_column("deals", "stage", nullable=False)
    if remaining_null == 0:
        op.alter_column("deals", "company_id", nullable=False)
    else:
        print(
            f"[WARN] {remaining_null} deal(s) still have NULL company_id "
            "(tenant has no companies). company_id constraint NOT applied. "
            "Create at least one company and re-run migration 0031 downgrade "
            "then upgrade to enforce this constraint."
        )

    # tasks
    op.alter_column("tasks", "due_date", nullable=False)
    op.alter_column("tasks", "assigned_to", nullable=False)
    op.alter_column("tasks", "related_to_type", nullable=False)
    op.alter_column("tasks", "related_to_id", nullable=False)
    op.alter_column("tasks", "status", nullable=False)

    # tickets
    op.alter_column("tickets", "priority", nullable=False)
    op.alter_column("tickets", "status", nullable=False)
    remaining_ticket_null = conn.execute(
        text("SELECT COUNT(*) FROM tickets WHERE customer_id IS NULL")
    ).scalar()
    if remaining_ticket_null == 0:
        op.alter_column("tickets", "customer_id", nullable=False)
    else:
        print(
            f"[WARN] {remaining_ticket_null} ticket(s) still have NULL "
            "customer_id. customer_id constraint NOT applied."
        )

    # quotations
    op.alter_column("quotations", "valid_until", nullable=False)

    # invoices
    op.alter_column("invoices", "due_date", nullable=False)

    # users
    op.alter_column("users", "first_name", nullable=False)
    op.alter_column("users", "last_name", nullable=False)


def downgrade() -> None:
    # Restore all columns to nullable (reverse order)
    op.alter_column("users", "last_name", nullable=True)
    op.alter_column("users", "first_name", nullable=True)

    op.alter_column("invoices", "due_date", nullable=True)
    op.alter_column("quotations", "valid_until", nullable=True)

    op.alter_column("tickets", "status", nullable=True)
    op.alter_column("tickets", "priority", nullable=True)
    op.alter_column("tickets", "customer_id", nullable=True)

    op.alter_column("tasks", "status", nullable=True)
    op.alter_column("tasks", "related_to_id", nullable=True)
    op.alter_column("tasks", "related_to_type", nullable=True)
    op.alter_column("tasks", "assigned_to", nullable=True)
    op.alter_column("tasks", "due_date", nullable=True)

    op.alter_column("deals", "stage", nullable=True)
    op.alter_column("deals", "amount", nullable=True)
    op.alter_column("deals", "company_id", nullable=True)
    op.alter_column("deals", "expected_close_date", nullable=True)

    op.alter_column("customers", "email", nullable=True)
    op.alter_column("customers", "last_name", nullable=True)

    op.alter_column("companies", "industry", nullable=True)

    op.alter_column("contacts", "email", nullable=True)
    op.alter_column("contacts", "last_name", nullable=True)

    op.alter_column("leads", "last_name", nullable=True)
