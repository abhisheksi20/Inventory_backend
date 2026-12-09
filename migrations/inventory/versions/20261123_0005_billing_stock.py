"""Product tax fields and idempotent stock commits.

Revision ID: 0005_billing_stock
Revises: 0004_import_jobs
Create Date: 2026-11-23
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005_billing_stock"
down_revision: str | None = "0004_import_jobs"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("products", sa.Column("hsn_code", sa.String(length=8), nullable=True))
    op.add_column("products", sa.Column("gst_rate", sa.Numeric(5, 2), nullable=True))
    op.create_table(
        "stock_commits",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("bill_id", sa.Uuid(), nullable=False),
        sa.Column("action", sa.String(length=16), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "bill_id", "action", name="uq_stock_commits_bill_action"),
    )
    op.create_table(
        "stock_commit_lines",
        sa.Column("commit_id", sa.Uuid(), nullable=False),
        sa.Column("product_id", sa.Uuid(), nullable=False),
        sa.Column("quantity", sa.Numeric(18, 4), nullable=False),
        sa.Column("tracked", sa.Boolean(), nullable=False),
        sa.ForeignKeyConstraint(["commit_id"], ["stock_commits.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["product_id"], ["products.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("commit_id", "product_id"),
    )


def downgrade() -> None:
    op.drop_table("stock_commit_lines")
    op.drop_table("stock_commits")
    op.drop_column("products", "gst_rate")
    op.drop_column("products", "hsn_code")
