"""Initial inventory schema.

Revision ID: 0001_inventory_schema
Revises:
Create Date: 2026-11-22
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001_inventory_schema"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    product_status = postgresql.ENUM("active", "archived", name="product_status")
    movement_type = postgresql.ENUM(
        "opening",
        "adjustment",
        "purchase",
        "sale",
        name="inventory_movement_type",
    )
    product_status.create(op.get_bind(), checkfirst=True)
    movement_type.create(op.get_bind(), checkfirst=True)

    op.create_table(
        "units",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("symbol", sa.String(length=16), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "name", name="uq_units_tenant_name"),
        sa.UniqueConstraint("tenant_id", "symbol", name="uq_units_tenant_symbol"),
    )
    op.create_index("ix_units_tenant_id", "units", ["tenant_id"])

    op.create_table(
        "categories",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "name", name="uq_categories_tenant_name"),
    )
    op.create_index("ix_categories_tenant_id", "categories", ["tenant_id"])

    op.create_table(
        "products",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("sku", sa.String(length=64), nullable=False),
        sa.Column("barcode", sa.String(length=64), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("category_id", sa.Uuid(), nullable=True),
        sa.Column("unit_id", sa.Uuid(), nullable=True),
        sa.Column("purchase_price", sa.Numeric(18, 4), nullable=False),
        sa.Column("selling_price", sa.Numeric(18, 4), nullable=False),
        sa.Column("opening_stock", sa.Numeric(18, 4), nullable=False),
        sa.Column("current_stock", sa.Numeric(18, 4), nullable=False),
        sa.Column("low_stock_threshold", sa.Numeric(18, 4), nullable=False),
        sa.Column("track_inventory", sa.Boolean(), nullable=False),
        sa.Column(
            "status",
            postgresql.ENUM("active", "archived", name="product_status", create_type=False),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("purchase_price >= 0", name="ck_products_purchase_price_non_negative"),
        sa.CheckConstraint("selling_price >= 0", name="ck_products_selling_price_non_negative"),
        sa.CheckConstraint("opening_stock >= 0", name="ck_products_opening_stock_non_negative"),
        sa.CheckConstraint("current_stock >= 0", name="ck_products_current_stock_non_negative"),
        sa.CheckConstraint(
            "low_stock_threshold >= 0",
            name="ck_products_low_stock_threshold_non_negative",
        ),
        sa.ForeignKeyConstraint(["category_id"], ["categories.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["unit_id"], ["units.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "sku", name="uq_products_tenant_sku"),
    )
    op.create_index("ix_products_tenant_status", "products", ["tenant_id", "status"])
    op.create_index("ix_products_tenant_name", "products", ["tenant_id", "name"])
    op.create_index(
        "uq_products_tenant_barcode",
        "products",
        ["tenant_id", "barcode"],
        unique=True,
        postgresql_where=sa.text("barcode IS NOT NULL"),
    )

    op.create_table(
        "inventory_movements",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("product_id", sa.Uuid(), nullable=False),
        sa.Column(
            "movement_type",
            postgresql.ENUM(
                "opening",
                "adjustment",
                "purchase",
                "sale",
                name="inventory_movement_type",
                create_type=False,
            ),
            nullable=False,
        ),
        sa.Column("quantity_delta", sa.Numeric(18, 4), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["product_id"], ["products.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_inventory_movements_tenant_product",
        "inventory_movements",
        ["tenant_id", "product_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_inventory_movements_tenant_product", table_name="inventory_movements")
    op.drop_table("inventory_movements")
    op.drop_index("uq_products_tenant_barcode", table_name="products")
    op.drop_index("ix_products_tenant_name", table_name="products")
    op.drop_index("ix_products_tenant_status", table_name="products")
    op.drop_table("products")
    op.drop_index("ix_categories_tenant_id", table_name="categories")
    op.drop_table("categories")
    op.drop_index("ix_units_tenant_id", table_name="units")
    op.drop_table("units")
    postgresql.ENUM(name="inventory_movement_type").drop(op.get_bind(), checkfirst=True)
    postgresql.ENUM(name="product_status").drop(op.get_bind(), checkfirst=True)
