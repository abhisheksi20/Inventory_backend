from datetime import UTC, datetime
from uuid import UUID

import pytest
from httpx import ASGITransport, AsyncClient

from services.bootstrap.app import create_app
from services.bootstrap.config import Settings
from services.bootstrap.errors import AppError
from services.inventory.api.schemas import (
    CategoryListResponse,
    CreateProductRequest,
    ListProductsParams,
    PageMeta,
    ProductListResponse,
    ProductResponse,
    UnitListResponse,
)

TOKEN = "test-internal-token"
TENANT = UUID("11111111-1111-1111-1111-111111111111")
OTHER = UUID("99999999-9999-9999-9999-999999999999")


class FakeInventory:
    def __init__(self) -> None:
        self.calls: list[tuple[UUID, ListProductsParams]] = []
        self.created: list[tuple[UUID, CreateProductRequest]] = []
        self.updated: list[tuple[UUID, UUID, CreateProductRequest]] = []

    async def list_products(
        self,
        tenant_id: UUID,
        params: ListProductsParams,
    ) -> ProductListResponse:
        self.calls.append((tenant_id, params))
        return ProductListResponse(
            data=[],
            meta=PageMeta(page=params.page, page_size=params.page_size, total=0),
        )

    async def create_product(
        self,
        tenant_id: UUID,
        body: CreateProductRequest,
    ) -> ProductResponse:
        self.created.append((tenant_id, body))
        if body.sku == "DUPLICATE":
            raise AppError(
                code="CONFLICT",
                message="A product with this SKU already exists",
                status_code=409,
            )
        now = datetime.now(UTC)
        return ProductResponse(
            id=UUID("44444444-4444-4444-4444-444444444410"),
            name=body.name,
            sku=body.sku,
            barcode=body.barcode,
            description=body.description,
            category=None,
            unit=None,
            purchase_price=body.purchase_price,
            selling_price=body.selling_price,
            opening_stock=body.opening_stock,
            current_stock=body.opening_stock,
            low_stock_threshold=body.low_stock_threshold,
            track_inventory=body.track_inventory,
            status="active",
            created_at=now,
            updated_at=now,
        )

    async def get_product(self, tenant_id: UUID, product_id: UUID) -> ProductResponse:
        del tenant_id
        return _product(product_id, "Loaded Pen", "SKU-LOADED")

    async def update_product(
        self,
        tenant_id: UUID,
        product_id: UUID,
        body: CreateProductRequest,
    ) -> ProductResponse:
        self.updated.append((tenant_id, product_id, body))
        return _product(product_id, body.name, body.sku)

    async def list_categories(self, tenant_id: UUID) -> CategoryListResponse:
        del tenant_id
        return CategoryListResponse(data=[])

    async def list_units(self, tenant_id: UUID) -> UnitListResponse:
        del tenant_id
        return UnitListResponse(data=[])

    async def create_category(self, tenant_id: UUID, body):
        del tenant_id, body
        raise NotImplementedError

    async def create_tag(self, tenant_id: UUID, body):
        del tenant_id, body
        raise NotImplementedError

    async def list_tags(self, tenant_id: UUID):
        del tenant_id
        from services.inventory.api.schemas import TagListResponse

        return TagListResponse(data=[])


def _settings(**overrides) -> Settings:
    values = {
        "environment": "development",
        "dev_auth_mode": True,
        "dev_tenant_id": TENANT,
        "internal_service_token": TOKEN,
        "cors_origins": "http://localhost:3000",
    }
    values.update(overrides)
    return Settings(**values)


async def _client(app):
    transport = ASGITransport(app=app)
    return AsyncClient(transport=transport, base_url="http://gateway")


@pytest.mark.asyncio
async def test_download_product_import_sample() -> None:
    app = create_app(
        _settings(),
        catalog_api=FakeInventory(),
        check_redis=_ok,
        check_database=_ok,
        start_worker=False,
    )
    async with await _client(app) as client:
        response = await client.get("/api/v1/inventory/imports/sample")
    assert response.status_code == 200
    assert "text/csv" in response.headers.get("content-type", "")
    body = response.text
    assert body.startswith("name,sku,")
    assert "SKU-SAMPLE-001" in body


@pytest.mark.asyncio
async def test_health() -> None:
    app = create_app(
        _settings(),
        catalog_api=FakeInventory(),
        check_redis=_ok,
        check_database=_ok,
        start_worker=False,
    )
    async with await _client(app) as client:
        response = await client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert response.headers["x-request-id"]


@pytest.mark.asyncio
async def test_ready_reports_dependency_failure() -> None:
    async def redis_down() -> None:
        raise ConnectionError("redis down")

    app = create_app(
        _settings(),
        catalog_api=FakeInventory(),
        check_redis=redis_down,
        check_database=_ok,
        start_worker=False,
    )
    async with await _client(app) as client:
        response = await client.get("/ready")
    assert response.status_code == 503
    assert response.json()["checks"]["redis"] == "error"
    assert response.json()["checks"]["database"] == "ok"


@pytest.mark.asyncio
async def test_list_uses_server_tenant_not_header() -> None:
    inventory = FakeInventory()
    app = create_app(
        _settings(),
        catalog_api=inventory,
        check_redis=_ok,
        check_database=_ok,
        start_worker=False,
    )
    async with await _client(app) as client:
        response = await client.get(
            "/api/v1/inventory/products",
            params={"search": "shirt", "page": 2, "page_size": 10},
            headers={"x-tenant-id": str(OTHER)},
        )
    assert response.status_code == 200
    body = response.json()
    assert body["meta"] == {"page": 2, "page_size": 10, "total": 0}
    assert "error" not in body
    assert inventory.calls[0][0] == TENANT
    assert inventory.calls[0][1].search == "shirt"


@pytest.mark.asyncio
async def test_list_requires_authentication_when_dev_auth_is_off() -> None:
    inventory = FakeInventory()
    app = create_app(
        _settings(dev_auth_mode=False, dev_tenant_id=None),
        catalog_api=inventory,
        check_redis=_ok,
        check_database=_ok,
        start_worker=False,
    )
    async with await _client(app) as client:
        response = await client.get("/api/v1/inventory/products")
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "UNAUTHENTICATED"
    assert inventory.calls == []


@pytest.mark.asyncio
async def test_list_rejects_unknown_sort_field() -> None:
    app = create_app(
        _settings(),
        catalog_api=FakeInventory(),
        check_redis=_ok,
        check_database=_ok,
        start_worker=False,
    )
    async with await _client(app) as client:
        response = await client.get(
            "/api/v1/inventory/products",
            params={"sort_by": "password"},
        )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


@pytest.mark.asyncio
async def test_create_uses_server_tenant_not_header() -> None:
    inventory = FakeInventory()
    app = create_app(
        _settings(),
        catalog_api=inventory,
        check_redis=_ok,
        check_database=_ok,
        start_worker=False,
    )
    async with await _client(app) as client:
        response = await client.post(
            "/api/v1/inventory/products",
            headers={"x-tenant-id": str(OTHER)},
            json={
                "name": "Blue Pen",
                "sku": "SKU-PEN-009",
                "purchase_price": "5.5",
                "selling_price": "12",
                "opening_stock": "20",
                "low_stock_threshold": "2",
                "track_inventory": True,
            },
        )
    assert response.status_code == 201
    body = response.json()
    assert body["sku"] == "SKU-PEN-009"
    assert "tenant_id" not in body
    assert inventory.created[0][0] == TENANT
    assert inventory.created[0][1].sku == "SKU-PEN-009"


@pytest.mark.asyncio
async def test_create_conflict_is_409() -> None:
    app = create_app(
        _settings(),
        catalog_api=FakeInventory(),
        check_redis=_ok,
        check_database=_ok,
        start_worker=False,
    )
    async with await _client(app) as client:
        response = await client.post(
            "/api/v1/inventory/products",
            json={
                "name": "Blue Pen",
                "sku": "DUPLICATE",
                "purchase_price": "1",
                "selling_price": "2",
                "opening_stock": "0",
                "low_stock_threshold": "0",
            },
        )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "CONFLICT"


@pytest.mark.asyncio
async def test_get_and_update_use_the_server_tenant() -> None:
    inventory = FakeInventory()
    product_id = UUID("44444444-4444-4444-4444-444444444401")
    app = create_app(
        _settings(),
        catalog_api=inventory,
        check_redis=_ok,
        check_database=_ok,
        start_worker=False,
    )
    async with await _client(app) as client:
        loaded = await client.get(f"/api/v1/inventory/products/{product_id}")
        updated = await client.put(
            f"/api/v1/inventory/products/{product_id}",
            headers={"x-tenant-id": str(OTHER)},
            json={
                "name": "Edited Pen",
                "sku": "SKU-EDIT-001",
                "purchase_price": "1",
                "selling_price": "2",
                "opening_stock": "3",
                "low_stock_threshold": "0",
            },
        )
    assert loaded.status_code == 200
    assert loaded.json()["name"] == "Loaded Pen"
    assert updated.status_code == 200
    assert updated.json()["name"] == "Edited Pen"
    assert "tenant_id" not in updated.json()
    assert inventory.updated[0][0] == TENANT
    assert inventory.updated[0][1] == product_id


def _product(product_id: UUID, name: str, sku: str) -> ProductResponse:
    now = datetime.now(UTC)
    return ProductResponse(
        id=product_id,
        name=name,
        sku=sku,
        barcode=None,
        description=None,
        category=None,
        unit=None,
        purchase_price="1.0000",
        selling_price="2.0000",
        opening_stock="3.0000",
        current_stock="3.0000",
        low_stock_threshold="0.0000",
        track_inventory=True,
        status="active",
        created_at=now,
        updated_at=now,
    )


async def _ok() -> None:
    return None


