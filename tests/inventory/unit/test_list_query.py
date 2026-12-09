from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

import pytest

from services.inventory.api.mappers import list_params_to_query, product_to_response
from services.inventory.api.schemas import ListProductsParams
from services.inventory.domain.entities.product import (
    CategorySummary,
    Product,
    ProductStatus,
    UnitSummary,
)
from services.inventory.domain.errors import DomainError
from services.inventory.domain.queries.list_products import (
    ListProductsQuery,
    SortField,
    SortOrder,
    StatusFilter,
)

TENANT = UUID("11111111-1111-1111-1111-111111111111")


def test_query_rejects_page_size_above_cap() -> None:
    with pytest.raises(DomainError):
        ListProductsQuery(
            tenant_id=TENANT,
            page=1,
            page_size=101,
            search=None,
            category_id=None,
            status=StatusFilter.ACTIVE,
            sort_by=SortField.NAME,
            sort_order=SortOrder.ASC,
        )


def test_query_rejects_unknown_sort_value() -> None:
    with pytest.raises(ValueError):
        SortField("name;drop")


def test_list_params_default_to_active_name_sort() -> None:
    params = ListProductsParams(page=1, page_size=20)
    query = list_params_to_query(TENANT, params)
    assert query.status == StatusFilter.ACTIVE
    assert query.sort_by == SortField.NAME
    assert query.sort_order == SortOrder.ASC
    assert query.tenant_id == TENANT


def test_product_response_serializes_decimals_as_strings() -> None:
    now = datetime(2026, 11, 22, tzinfo=UTC)
    product = Product(
        id=UUID("44444444-4444-4444-4444-444444444401"),
        tenant_id=TENANT,
        name="100% Cotton Shirt",
        sku="SKU-SHIRT-001",
        barcode=None,
        description=None,
        note=None,
        tags=(),
        media=(),
        category=CategorySummary(id=UUID("33333333-3333-3333-3333-333333333301"), name="Apparel"),
        unit=UnitSummary(
            id=UUID("22222222-2222-2222-2222-222222222201"),
            name="Pieces",
            symbol="pcs",
        ),
        purchase_price=Decimal("10"),
        selling_price=Decimal("499.5"),
        opening_stock=Decimal("1"),
        current_stock=Decimal("2"),
        low_stock_threshold=Decimal("0.5"),
        track_inventory=True,
        status=ProductStatus.ACTIVE,
        created_at=now,
        updated_at=now,
    )
    response = product_to_response(product)
    assert response.selling_price == "499.5000"
    assert response.current_stock == "2.0000"
    assert response.category is not None
    assert response.category.name == "Apparel"