"""Add next_invoice_date to invoices

Revision ID: 0029
Revises: 0028
Create Date: 2026-07-19

Invoice.next_invoice_date is required by the recurring invoice cron job
(app/tasks/recurring_invoices.py::generate_recurring_invoices). Without
this column the daily 3 AM task crashes immediately with AttributeError.

The column is NULL for non-recurring invoices. For recurring invoices it is
set at create time (service layer) and advanced forward after each clone
(task layer) so the same invoice is not re-cloned on the next run.
"""
from alembic import op
import sqlalchemy as sa

revision = "0029"
down_revision = "0028"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "invoices",
        sa.Column("next_invoice_date", sa.Date(), nullable=True),
    )
    op.create_index(
        "ix_invoices_next_invoice_date",
        "invoices",
        ["next_invoice_date"],
        # Partial index — only indexes rows where the column is set,
        # keeping the index small and the cron query fast.
        postgresql_where=sa.text("next_invoice_date IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("ix_invoices_next_invoice_date", table_name="invoices")
    op.drop_column("invoices", "next_invoice_date")
