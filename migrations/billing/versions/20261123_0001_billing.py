"""billing tables

Revision ID: 0001_billing
Revises:
Create Date: 2026-11-23
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0001_billing"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "billing_profiles",
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("legal_name", sa.String(200), nullable=False),
        sa.Column("address", sa.Text(), nullable=False),
        sa.Column("state", sa.String(80), nullable=False),
        sa.Column("phone", sa.String(20), nullable=False),
        sa.Column("gstin", sa.String(15), nullable=False),
        sa.Column("invoice_prefix", sa.String(16), nullable=False),
        sa.Column("terms", sa.Text(), nullable=False),
        sa.Column("next_number", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("tenant_id"),
    )
    op.create_table(
        "billing_gst_rates",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("percent", sa.Numeric(5, 2), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "percent", name="uq_billing_gst_rates"),
    )
    op.create_index("ix_billing_gst_rates_tenant_id", "billing_gst_rates", ["tenant_id"])
    op.create_table(
        "billing_customers",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("phone", sa.String(20), nullable=False),
        sa.Column("address", sa.Text(), nullable=False),
        sa.Column("state", sa.String(80), nullable=False),
        sa.Column("gstin", sa.String(15), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_billing_customers_tenant_id", "billing_customers", ["tenant_id"])
    op.create_table(
        "billing_bills",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=True),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("number", sa.String(32), nullable=True),
        sa.Column("seller_name", sa.String(200), nullable=False),
        sa.Column("seller_address", sa.Text(), nullable=False),
        sa.Column("seller_state", sa.String(80), nullable=False),
        sa.Column("seller_phone", sa.String(20), nullable=False),
        sa.Column("seller_gstin", sa.String(15), nullable=False),
        sa.Column("seller_terms", sa.Text(), nullable=False),
        sa.Column("customer_name", sa.String(200), nullable=False),
        sa.Column("customer_phone", sa.String(20), nullable=False),
        sa.Column("customer_address", sa.Text(), nullable=False),
        sa.Column("customer_state", sa.String(80), nullable=False),
        sa.Column("customer_gstin", sa.String(15), nullable=False),
        sa.Column("subtotal", sa.Numeric(18, 4), nullable=False),
        sa.Column("tax_total", sa.Numeric(18, 4), nullable=False),
        sa.Column("round_off", sa.Numeric(18, 4), nullable=False),
        sa.Column("grand_total", sa.Numeric(18, 4), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_billing_bills_tenant_id", "billing_bills", ["tenant_id"])
    op.create_table(
        "billing_bill_lines",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("bill_id", sa.Uuid(), nullable=False),
        sa.Column("product_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("sku", sa.String(64), nullable=False),
        sa.Column("hsn_code", sa.String(8), nullable=False),
        sa.Column("quantity", sa.Numeric(18, 4), nullable=False),
        sa.Column("rate", sa.Numeric(18, 4), nullable=False),
        sa.Column("gst_percent", sa.Numeric(5, 2), nullable=False),
        sa.Column("taxable", sa.Numeric(18, 4), nullable=False),
        sa.Column("cgst", sa.Numeric(18, 4), nullable=False),
        sa.Column("sgst", sa.Numeric(18, 4), nullable=False),
        sa.Column("igst", sa.Numeric(18, 4), nullable=False),
        sa.Column("line_total", sa.Numeric(18, 4), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["bill_id"], ["billing_bills.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_billing_bill_lines_bill_id", "billing_bill_lines", ["bill_id"])


def downgrade() -> None:
    op.drop_table("billing_bill_lines")
    op.drop_table("billing_bills")
    op.drop_table("billing_customers")
    op.drop_table("billing_gst_rates")
    op.drop_table("billing_profiles")
