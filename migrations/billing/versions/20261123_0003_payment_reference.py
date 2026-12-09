"""payment reference for UPI, bank, and POS

Revision ID: 0003_payment_reference
Revises: 0002_billing_commerce
Create Date: 2026-11-23
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003_payment_reference"
down_revision: str | None = "0002_billing_commerce"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "billing_payments",
        sa.Column("reference", sa.String(64), nullable=False, server_default=""),
    )
    op.alter_column("billing_payments", "reference", server_default=None)


def downgrade() -> None:
    op.drop_column("billing_payments", "reference")
