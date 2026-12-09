from __future__ import annotations

import os
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from testcontainers.community.postgres import PostgresContainer

from services.inventory.domain.commands.create_category import CreateCategoryCommand
from services.inventory.domain.commands.create_product import CreateProductCommand
from services.inventory.domain.commands.create_tag import CreateTagCommand
from services.inventory.domain.commands.update_product import UpdateProductCommand
from services.inventory.domain.entities.product import MovementType, ProductStatus
from services.inventory.domain.errors import ConflictError, DomainError
from services.inventory.domain.queries.list_products import (
    ListProductsQuery,
    SortField,
    SortOrder,
    StatusFilter,
)
from services.inventory.infrastructure.database.models import (
    CategoryModel,
    InventoryMovementModel,
    ProductModel,
    UnitModel,
)
from services.inventory.infrastructure.database.session import create_engine, create_session_factory
from services.inventory.infrastructure.media.local_store import LocalMediaStore
from services.inventory.infrastructure.repositories.sqlalchemy_product_repository import (
    SqlAlchemyProductRepository,
)

TENANT_A = UUID("11111111-1111-1111-1111-111111111111")
TENANT_B = UUID("99999999-9999-9999-9999-999999999999")


@pytest.fixture(scope="session")
def database_url() -> str:
    with PostgresContainer("postgres:16-alpine") as postgres:
        raw = postgres.get_connection_url()
        async_url = raw.replace("postgresql+psycopg2://", "postgresql+asyncpg://")
        if async_url.startswith("postgresql://"):
            async_url = "postgresql+asyncpg://" + async_url.removeprefix("postgresql://")
        os.environ["ALEMBIC_DATABASE_URL"] = async_url
        os.environ["INTERNAL_SERVICE_TOKEN"] = "test-internal-token"
        repo_root = Path(__file__).resolve().parents[3]
        config = Config(str(repo_root / "migrations" / "inventory" / "alembic.ini"))
        command.upgrade(config, "head")
        yield async_url


@pytest.fixture
async def session(database_url: str) -> AsyncIterator:
    engine = create_engine(database_url, null_pool=True)
    factory = create_session_factory(engine)
    async with factory() as db_session:
        try:
            yield db_session
        finally:
            await db_session.rollback()
    async with engine.begin() as connection:
        await connection.exec_driver_sql(
            "TRUNCATE TABLE import_jobs, product_media, product_tags, tags, inventory_movements, "
            "products, "
            "categories, units RESTART IDENTITY CASCADE"
        )
    await engine.dispose()


def _query(tenant_id: UUID, **overrides) -> ListProductsQuery:
    values = {
        "tenant_id": tenant_id,
        "page": 1,
        "page_size": 20,
        "search": None,
        "category_id": None,
        "status": StatusFilter.ACTIVE,
        "sort_by": SortField.NAME,
        "sort_order": SortOrder.ASC,
    }
    values.update(overrides)
    return ListProductsQuery(**values)


async def _add_product(
    db_session,
    *,
    tenant_id: UUID,
    name: str,
    sku: str,
    category_id: UUID | None = None,
    unit_id: UUID | None = None,
    barcode: str | None = None,
    status: ProductStatus = ProductStatus.ACTIVE,
    selling_price: str = "10.0000",
    current_stock: str = "1.0000",
) -> ProductModel:
    now = datetime.now(UTC)
    product = ProductModel(
        id=uuid4(),
        tenant_id=tenant_id,
        name=name,
        sku=sku,
        barcode=barcode,
        description=None,
        category_id=category_id,
        unit_id=unit_id,
        purchase_price=Decimal("1.0000"),
        selling_price=Decimal(selling_price),
        opening_stock=Decimal(current_stock),
        current_stock=Decimal(current_stock),
        low_stock_threshold=Decimal("1.0000"),
        track_inventory=True,
        status=status,
        created_at=now,
        updated_at=now,
    )
    db_session.add(product)
    await db_session.commit()
    return product


@pytest.mark.asyncio
async def test_tenant_isolation(session) -> None:
    await _add_product(session, tenant_id=TENANT_A, name="Alpha", sku="A-1")
    await _add_product(session, tenant_id=TENANT_B, name="Alpha", sku="A-1")
    items, total = await SqlAlchemyProductRepository(session).list_products(_query(TENANT_A))
    assert total == 1
    assert items[0].tenant_id == TENANT_A
    assert items[0].name == "Alpha"


@pytest.mark.asyncio
async def test_archived_products_are_hidden_by_default(session) -> None:
    await _add_product(session, tenant_id=TENANT_A, name="Visible", sku="V-1")
    await _add_product(
        session,
        tenant_id=TENANT_A,
        name="Hidden",
        sku="H-1",
        status=ProductStatus.ARCHIVED,
    )
    repo = SqlAlchemyProductRepository(session)
    active, active_total = await repo.list_products(_query(TENANT_A))
    archived, archived_total = await repo.list_products(
        _query(TENANT_A, status=StatusFilter.ARCHIVED)
    )
    everything, all_total = await repo.list_products(_query(TENANT_A, status=StatusFilter.ALL))
    assert active_total == 1
    assert active[0].sku == "V-1"
    assert archived_total == 1
    assert archived[0].sku == "H-1"
    assert all_total == 2
    assert len(everything) == 2


@pytest.mark.asyncio
async def test_search_treats_percent_as_literal(session) -> None:
    await _add_product(session, tenant_id=TENANT_A, name="100% Cotton Shirt", sku="SHIRT")
    await _add_product(session, tenant_id=TENANT_A, name="Plain Shirt", sku="PLAIN")
    items, total = await SqlAlchemyProductRepository(session).list_products(
        _query(TENANT_A, search="100%")
    )
    assert total == 1
    assert items[0].sku == "SHIRT"


@pytest.mark.asyncio
async def test_sort_by_name_and_pagination(session) -> None:
    await _add_product(session, tenant_id=TENANT_A, name="Bravo", sku="B")
    await _add_product(session, tenant_id=TENANT_A, name="Alpha", sku="A")
    await _add_product(session, tenant_id=TENANT_A, name="Charlie", sku="C")
    repo = SqlAlchemyProductRepository(session)
    page_one, total = await repo.list_products(
        _query(TENANT_A, page=1, page_size=2, sort_by=SortField.NAME, sort_order=SortOrder.ASC)
    )
    page_two, _ = await repo.list_products(
        _query(TENANT_A, page=2, page_size=2, sort_by=SortField.NAME, sort_order=SortOrder.ASC)
    )
    assert total == 3
    assert [item.name for item in page_one] == ["Alpha", "Bravo"]
    assert [item.name for item in page_two] == ["Charlie"]


@pytest.mark.asyncio
async def test_sku_is_unique_per_tenant_including_archived(session) -> None:
    await _add_product(
        session,
        tenant_id=TENANT_A,
        name="Old",
        sku="SAME",
        status=ProductStatus.ARCHIVED,
    )
    with pytest.raises(IntegrityError):
        await _add_product(session, tenant_id=TENANT_A, name="New", sku="SAME")
    await session.rollback()
    await _add_product(session, tenant_id=TENANT_B, name="Other", sku="SAME")


@pytest.mark.asyncio
async def test_barcode_unique_when_present_and_nulls_allowed(session) -> None:
    await _add_product(session, tenant_id=TENANT_A, name="One", sku="ONE", barcode=None)
    await _add_product(session, tenant_id=TENANT_A, name="Two", sku="TWO", barcode=None)
    await _add_product(session, tenant_id=TENANT_A, name="Three", sku="THREE", barcode="ABC")
    with pytest.raises(IntegrityError):
        await _add_product(session, tenant_id=TENANT_A, name="Four", sku="FOUR", barcode="ABC")
    await session.rollback()
    await _add_product(session, tenant_id=TENANT_B, name="Five", sku="FIVE", barcode="ABC")


@pytest.mark.asyncio
async def test_category_filter(session) -> None:
    now = datetime.now(UTC)
    category_id = uuid4()
    other_category = uuid4()
    session.add_all(
        [
            CategoryModel(
                id=category_id,
                tenant_id=TENANT_A,
                name="Apparel",
                created_at=now,
                updated_at=now,
            ),
            CategoryModel(
                id=other_category,
                tenant_id=TENANT_A,
                name="Stationery",
                created_at=now,
                updated_at=now,
            ),
        ]
    )
    await session.commit()
    await _add_product(session, tenant_id=TENANT_A, name="Shirt", sku="S", category_id=category_id)
    await _add_product(session, tenant_id=TENANT_A, name="Pen", sku="P", category_id=other_category)
    items, total = await SqlAlchemyProductRepository(session).list_products(
        _query(TENANT_A, category_id=category_id)
    )
    assert total == 1
    assert items[0].category is not None
    assert items[0].category.name == "Apparel"


@pytest.mark.asyncio
async def test_unit_is_loaded(session) -> None:
    now = datetime.now(UTC)
    unit_id = uuid4()
    session.add(
        UnitModel(
            id=unit_id,
            tenant_id=TENANT_A,
            name="Pieces",
            symbol="pcs",
            created_at=now,
            updated_at=now,
        )
    )
    await session.commit()
    await _add_product(session, tenant_id=TENANT_A, name="Shirt", sku="S", unit_id=unit_id)
    items, _ = await SqlAlchemyProductRepository(session).list_products(_query(TENANT_A))
    assert items[0].unit is not None
    assert items[0].unit.symbol == "pcs"


def _command(**overrides) -> CreateProductCommand:
    values = {
        "tenant_id": TENANT_A,
        "name": "Blue Pen",
        "sku": "SKU-PEN-009",
        "barcode": None,
        "description": None,
        "category_id": None,
        "unit_id": None,
        "purchase_price": Decimal("5.5000"),
        "selling_price": Decimal("12.0000"),
        "opening_stock": Decimal("20.0000"),
        "low_stock_threshold": Decimal("2.0000"),
        "track_inventory": True,
    }
    values.update(overrides)
    return CreateProductCommand(**values)


@pytest.mark.asyncio
async def test_create_product_writes_opening_movement(session) -> None:
    product = await SqlAlchemyProductRepository(session).add(_command())
    assert product.tenant_id == TENANT_A
    assert product.status == ProductStatus.ACTIVE
    assert product.current_stock == Decimal("20.0000")
    movements = (
        await session.scalars(
            select(InventoryMovementModel).where(InventoryMovementModel.product_id == product.id)
        )
    ).all()
    assert len(movements) == 1
    assert movements[0].movement_type == MovementType.OPENING
    assert movements[0].quantity_delta == Decimal("20.0000")
    assert movements[0].tenant_id == TENANT_A


@pytest.mark.asyncio
async def test_create_product_skips_movement_when_tracking_is_off(session) -> None:
    product = await SqlAlchemyProductRepository(session).add(_command(track_inventory=False))
    assert product.current_stock == Decimal("20.0000")
    movements = (
        await session.scalars(
            select(InventoryMovementModel).where(InventoryMovementModel.product_id == product.id)
        )
    ).all()
    assert movements == []


@pytest.mark.asyncio
async def test_create_product_rejects_duplicate_sku_and_barcode(session) -> None:
    await SqlAlchemyProductRepository(session).add(_command(barcode="8901000000099"))
    with pytest.raises(ConflictError, match="SKU"):
        await SqlAlchemyProductRepository(session).add(_command(name="Other", barcode=None))
    with pytest.raises(ConflictError, match="barcode"):
        await SqlAlchemyProductRepository(session).add(
            _command(sku="SKU-PEN-010", barcode="8901000000099")
        )


@pytest.mark.asyncio
async def test_create_product_rejects_category_from_another_tenant(session) -> None:
    now = datetime.now(UTC)
    category_id = uuid4()
    session.add(
        CategoryModel(
            id=category_id,
            tenant_id=TENANT_B,
            name="Foreign",
            created_at=now,
            updated_at=now,
        )
    )
    await session.commit()
    with pytest.raises(DomainError, match="category"):
        await SqlAlchemyProductRepository(session).add(_command(category_id=category_id))


@pytest.mark.asyncio
async def test_category_is_visible_only_to_its_tenant(session) -> None:
    repository = SqlAlchemyProductRepository(session)
    created = await repository.add_category(
        CreateCategoryCommand(tenant_id=TENANT_A, name="Hardware")
    )
    own = await repository.list_categories(TENANT_A)
    other = await repository.list_categories(TENANT_B)
    assert created.name in [item.name for item in own]
    assert "Hardware" not in [item.name for item in other]
    with pytest.raises(ConflictError, match="category"):
        await repository.add_category(CreateCategoryCommand(tenant_id=TENANT_A, name="Hardware"))


@pytest.mark.asyncio
async def test_ensure_category_names_creates_missing_categories_for_import(session) -> None:
    from services.inventory.domain.spreadsheet import commands_for_rows

    repository = SqlAlchemyProductRepository(session)
    await repository.add_category(CreateCategoryCommand(tenant_id=TENANT_A, name="Pantry"))
    mapping = await repository.ensure_category_names(TENANT_A, ["Grocery", "Pantry", "grocery"])
    assert "grocery" in mapping
    assert "pantry" in mapping
    rows = [
        {
            "_row": "2",
            "name": "Rice",
            "sku": "SKU-RICE",
            "category": "Grocery",
            "track_inventory": "yes",
        },
    ]
    commands = commands_for_rows(TENANT_A, rows, mapping, {})
    assert commands[0].category_id == mapping["grocery"]
    await repository.add_many(commands)
    categories = await repository.list_categories(TENANT_A)
    assert sorted(item.name for item in categories) == ["Grocery", "Pantry"]


@pytest.mark.asyncio
async def test_import_skips_rows_with_existing_sku_or_barcode(session) -> None:
    repository = SqlAlchemyProductRepository(session)
    await repository.add(_command(sku="SKU-EXIST", barcode="8901000000001"))
    created, skipped = await repository.add_many_from_import(
        [
            _command(sku="SKU-EXIST", barcode="8901000000099", name="Duplicate sku"),
            _command(sku="SKU-NEW-1", barcode="8901000000001", name="Duplicate barcode"),
            _command(sku="SKU-NEW-2", barcode="8901000000002", name="Fresh product"),
            _command(sku="SKU-NEW-2", barcode="8901000000003", name="Duplicate in file"),
        ],
    )
    assert created == 1
    assert skipped == 3


@pytest.mark.asyncio
async def test_product_stores_note_and_rejects_another_tenants_tag(session, tmp_path: Path) -> None:
    repository = SqlAlchemyProductRepository(session)
    own_tag = await repository.add_tag(CreateTagCommand(tenant_id=TENANT_A, name="Clearance"))
    foreign_tag = await repository.add_tag(CreateTagCommand(tenant_id=TENANT_B, name="Private"))
    product = await repository.add(_command(note="  Shelf A  ", tag_ids=(own_tag.id,)))
    assert product.note == "Shelf A"
    assert [tag.name for tag in product.tags] == ["Clearance"]
    with pytest.raises(DomainError, match="tag"):
        await repository.add(_command(sku="SKU-PEN-010", tag_ids=(foreign_tag.id,)))

    store = LocalMediaStore(tmp_path)
    image = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16
    other = await repository.add(_command(sku="SKU-PEN-011", track_inventory=False))
    with pytest.raises(DomainError, match="JPEG"):
        await repository.add_media(TENANT_A, other.id, b"GIF89a", store)
    stored = await repository.add_media(TENANT_A, other.id, image, store)
    with pytest.raises(DomainError, match="media"):
        await repository.open_media(TENANT_B, stored.id, store)
    path, content_type = await repository.open_media(TENANT_A, stored.id, store)
    assert content_type == "image/png"
    assert Path(path).is_file()

    for _ in range(5):
        await repository.add_media(TENANT_A, product.id, image, store)
    with pytest.raises(DomainError, match="5 images"):
        await repository.add_media(TENANT_A, product.id, image, store)


@pytest.mark.asyncio
async def test_update_product_keeps_stock_in_step_with_opening_stock(session) -> None:
    repository = SqlAlchemyProductRepository(session)
    created = await repository.add(_command())
    updated = await repository.update(
        UpdateProductCommand(
            product_id=created.id,
            tenant_id=TENANT_A,
            name="Blue Pen Updated",
            sku=created.sku,
            barcode=None,
            description="A blue pen",
            category_id=None,
            unit_id=None,
            purchase_price=Decimal("6.0000"),
            selling_price=Decimal("13.0000"),
            opening_stock=Decimal("18.0000"),
            low_stock_threshold=Decimal("3.0000"),
            track_inventory=True,
            note="Shelf B",
        )
    )
    assert updated.name == "Blue Pen Updated"
    assert updated.note == "Shelf B"
    assert updated.current_stock == Decimal("18.0000")
    assert updated.opening_stock == Decimal("18.0000")
    movement = await session.scalar(
        select(InventoryMovementModel).where(InventoryMovementModel.product_id == created.id)
    )
    assert movement is not None
    assert movement.quantity_delta == Decimal("18.0000")
    with pytest.raises(DomainError, match="product was not found"):
        await repository.get(TENANT_B, created.id)
