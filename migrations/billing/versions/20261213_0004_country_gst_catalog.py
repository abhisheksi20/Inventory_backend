"""country gst catalog and profile country

Revision ID: 0004_country_gst
Revises: 0003_payment_reference
Create Date: 2026-12-13
"""

from collections.abc import Sequence
from uuid import UUID

import sqlalchemy as sa
from alembic import op

revision: str = "0004_country_gst"
down_revision: str | None = "0003_payment_reference"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_IN_RATES: list[tuple[str, str, int]] = [
    ("00000000-0000-0000-0000-000000000001", "0.00", 0),
    ("00000000-0000-0000-0000-000000000002", "5.00", 1),
    ("00000000-0000-0000-0000-000000000003", "12.00", 2),
    ("00000000-0000-0000-0000-000000000004", "18.00", 3),
    ("00000000-0000-0000-0000-000000000005", "28.00", 4),
]


def upgrade() -> None:
    op.create_table(
        "billing_country_gst_rates",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("country_code", sa.String(2), nullable=False),
        sa.Column("percent", sa.Numeric(5, 2), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "country_code",
            "percent",
            name="uq_billing_country_gst_rates",
        ),
    )
    op.create_index(
        "ix_billing_country_gst_rates_country",
        "billing_country_gst_rates",
        ["country_code"],
    )
    op.bulk_insert(
        sa.table(
            "billing_country_gst_rates",
            sa.column("id", sa.Uuid()),
            sa.column("country_code", sa.String()),
            sa.column("percent", sa.Numeric(5, 2)),
            sa.column("sort_order", sa.Integer()),
        ),
        [
            {
                "id": UUID(rate_id),
                "country_code": "IN",
                "percent": percent,
                "sort_order": order,
            }
            for rate_id, percent, order in _IN_RATES
        ],
    )
    op.add_column(
        "billing_profiles",
        sa.Column(
            "country_code",
            sa.String(2),
            nullable=False,
            server_default="IN",
        ),
    )
    op.alter_column("billing_profiles", "country_code", server_default=None)


def downgrade() -> None:
    op.drop_column("billing_profiles", "country_code")
    op.drop_index("ix_billing_country_gst_rates_country", table_name="billing_country_gst_rates")
    op.drop_table("billing_country_gst_rates")