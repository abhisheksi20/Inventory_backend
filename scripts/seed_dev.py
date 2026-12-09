"""Insert idempotent sample products for the configured dev tenant."""

from __future__ import annotations

import asyncio
import os
from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select

from services.bootstrap.config import get_settings
from services.inventory.domain.entities.product import ProductStatus
from services.inventory.infrastructure.database.models import CategoryModel, ProductModel, UnitModel
from services.inventory.infrastructure.database.session import create_engine, create_session_factory

TENANT_ENV = "DEV_TENANT_ID"

UNIT_ID = UUID("22222222-2222-2222-2222-222222222201")
APPAREL_ID = UUID("33333333-3333-3333-3333-333333333301")
STATIONERY_ID = UUID("33333333-3333-3333-3333-333333333302")


def _required_tenant() -> UUID:
    settings = get_settings()
    if settings.dev_tenant_id is not None:
        return settings.dev_tenant_id
    raw = os.getenv(TENANT_ENV)
    if not raw:
        raise SystemExit(
            f"{TENANT_ENV} is required. Copy .env.example to .env at the repo root "
            "and set DEV_TENANT_ID, or export it in your shell."
        )
    return UUID(raw)


async def seed() -> None:
    tenant_id = _required_tenant()
    settings = get_settings()
    database_url = os.getenv("DATABASE_URL", settings.database_url)
    engine = create_engine(database_url)
    session_factory = create_session_factory(engine)
    now = datetime.now(UTC)

    async with session_factory() as session:
        existing_unit = await session.get(UnitModel, UNIT_ID)
        if existing_unit is None:
            session.add(
                UnitModel(
                    id=UNIT_ID,
                    tenant_id=tenant_id,
                    name="Pieces",
                    symbol="pcs",
                    created_at=now,
                    updated_at=now,
                )
            )

        if await session.get(CategoryModel, APPAREL_ID) is None:
            session.add(
                CategoryModel(
                    id=APPAREL_ID,
                    tenant_id=tenant_id,
                    name="Apparel",
                    created_at=now,
                    updated_at=now,
                )
            )
        if await session.get(CategoryModel, STATIONERY_ID) is None:
            session.add(
                CategoryModel(
                    id=STATIONERY_ID,
                    tenant_id=tenant_id,
                    name="Stationery",
                    created_at=now,
                    updated_at=now,
                )
            )

        products = [
            {
                "id": UUID("44444444-4444-4444-4444-444444444401"),
                "name": "100% Cotton Shirt",
                "sku": "SKU-SHIRT-001",
                "barcode": "8901000000011",
                "description": "Cotton shirt tracked in pieces.",
                "category_id": APPAREL_ID,
                "purchase_price": Decimal("300.0000"),
                "selling_price": Decimal("499.0000"),
                "opening_stock": Decimal("25.0000"),
                "current_stock": Decimal("25.0000"),
                "low_stock_threshold": Decimal("5.0000"),
                "status": ProductStatus.ACTIVE,
            },
            {
                "id": UUID("44444444-4444-4444-4444-444444444402"),
                "name": "A5 Notebook",
                "sku": "SKU-NOTE-001",
                "barcode": "8901000000028",
                "description": "Ruled notebook.",
                "category_id": STATIONERY_ID,
                "purchase_price": Decimal("20.0000"),
                "selling_price": Decimal("45.0000"),
                "opening_stock": Decimal("100.0000"),
                "current_stock": Decimal("100.0000"),
                "low_stock_threshold": Decimal("10.0000"),
                "status": ProductStatus.ACTIVE,
            },
            {
                "id": UUID("44444444-4444-4444-4444-444444444403"),
                "name": "Wool Scarf",
                "sku": "SKU-SCARF-001",
                "barcode": "8901000000035",
                "description": "Archived sample. Hidden from the default list.",
                "category_id": APPAREL_ID,
                "purchase_price": Decimal("150.0000"),
                "selling_price": Decimal("250.0000"),
                "opening_stock": Decimal("4.0000"),
                "current_stock": Decimal("4.0000"),
                "low_stock_threshold": Decimal("2.0000"),
                "status": ProductStatus.ARCHIVED,
            },
        ]

        for item in products:
            found = await session.scalar(select(ProductModel).where(ProductModel.id == item["id"]))
            if found is not None:
                continue
            session.add(
                ProductModel(
                    tenant_id=tenant_id,
                    unit_id=UNIT_ID,
                    track_inventory=True,
                    created_at=now,
                    updated_at=now,
                    **item,
                )
            )

        await session.commit()

    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(seed())