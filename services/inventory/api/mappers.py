from __future__ import annotations

from decimal import Decimal, InvalidOperation
from uuid import UUID

from services.bootstrap.errors import AppError
from services.inventory.api.schemas import (
    CategoryListResponse,
    CategorySummary,
    CreateProductRequest,
    ListProductsParams,
    MediaItem,
    NameRequest,
    PageMeta,
    ProductListResponse,
    ProductResponse,
    TagListResponse,
    TagSummary,
    UnitListResponse,
    UnitSummary,
)
from services.inventory.domain.commands.create_category import CreateCategoryCommand
from services.inventory.domain.commands.create_product import CreateProductCommand
from services.inventory.domain.commands.create_tag import CreateTagCommand
from services.inventory.domain.commands.update_product import UpdateProductCommand
from services.inventory.domain.entities.product import (
    CategorySummary as CategoryEntity,
)
from services.inventory.domain.entities.product import (
    Product,
)
from services.inventory.domain.entities.product import (
    TagSummary as TagEntity,
)
from services.inventory.domain.entities.product import (
    UnitSummary as UnitEntity,
)
from services.inventory.domain.errors import ConflictError, DomainError
from services.inventory.domain.queries.list_products import (
    ListProductsQuery,
    ListProductsResult,
    SortField,
    SortOrder,
    StatusFilter,
)


def map_domain_error(exc: Exception) -> AppError:
    if isinstance(exc, ConflictError):
        return AppError(code="CONFLICT", message=exc.message, status_code=409)
    if isinstance(exc, DomainError):
        return AppError(code="VALIDATION_ERROR", message=exc.message, status_code=422)
    return AppError(code="INTERNAL_ERROR", message="Inventory request failed", status_code=500)


def decimal_to_str(value: Decimal) -> str:
    return format(value.quantize(Decimal("0.0001")), "f")


def list_params_to_query(tenant_id: UUID, params: ListProductsParams) -> ListProductsQuery:
    status_map = {
        "active": StatusFilter.ACTIVE,
        "archived": StatusFilter.ARCHIVED,
        "all": StatusFilter.ALL,
    }
    sort_map = {
        "name": SortField.NAME,
        "sku": SortField.SKU,
        "created_at": SortField.CREATED_AT,
        "updated_at": SortField.UPDATED_AT,
        "current_stock": SortField.CURRENT_STOCK,
        "selling_price": SortField.SELLING_PRICE,
    }
    order_map = {"asc": SortOrder.ASC, "desc": SortOrder.DESC}
    return ListProductsQuery(
        tenant_id=tenant_id,
        page=params.page,
        page_size=params.page_size,
        search=params.search,
        category_id=params.category_id,
        status=status_map[params.status],
        sort_by=sort_map[params.sort_by],
        sort_order=order_map[params.sort_order],
    )


def create_request_to_command(tenant_id: UUID, body: CreateProductRequest) -> CreateProductCommand:
    gst = _optional_decimal(body.gst_rate, "gst_rate")
    return CreateProductCommand(
        tenant_id=tenant_id,
        name=body.name,
        sku=body.sku,
        barcode=body.barcode,
        description=body.description,
        category_id=body.category_id,
        unit_id=body.unit_id,
        purchase_price=Decimal(body.purchase_price),
        selling_price=Decimal(body.selling_price),
        opening_stock=Decimal(body.opening_stock),
        low_stock_threshold=Decimal(body.low_stock_threshold),
        track_inventory=body.track_inventory,
        note=body.note,
        tag_ids=tuple(body.tag_ids),
        hsn_code=body.hsn_code,
        gst_rate=gst,
    )


def update_request_to_command(
    tenant_id: UUID,
    product_id: UUID,
    body: CreateProductRequest,
) -> UpdateProductCommand:
    gst = _optional_decimal(body.gst_rate, "gst_rate")
    return UpdateProductCommand(
        product_id=product_id,
        tenant_id=tenant_id,
        name=body.name,
        sku=body.sku,
        barcode=body.barcode,
        description=body.description,
        category_id=body.category_id,
        unit_id=body.unit_id,
        purchase_price=Decimal(body.purchase_price),
        selling_price=Decimal(body.selling_price),
        opening_stock=Decimal(body.opening_stock),
        low_stock_threshold=Decimal(body.low_stock_threshold),
        track_inventory=body.track_inventory,
        note=body.note,
        tag_ids=tuple(body.tag_ids),
        hsn_code=body.hsn_code,
        gst_rate=gst,
    )


def name_to_category_command(tenant_id: UUID, body: NameRequest) -> CreateCategoryCommand:
    return CreateCategoryCommand(tenant_id=tenant_id, name=body.name)


def name_to_tag_command(tenant_id: UUID, body: NameRequest) -> CreateTagCommand:
    return CreateTagCommand(tenant_id=tenant_id, name=body.name)


def product_to_response(product: Product) -> ProductResponse:
    status = product.status.value
    category = None
    if product.category is not None:
        category = CategorySummary(id=product.category.id, name=product.category.name)
    unit = None
    if product.unit is not None:
        unit = UnitSummary(
            id=product.unit.id,
            name=product.unit.name,
            symbol=product.unit.symbol,
        )
    return ProductResponse(
        id=product.id,
        name=product.name,
        sku=product.sku,
        barcode=product.barcode,
        description=product.description,
        note=product.note,
        tags=[TagSummary(id=tag.id, name=tag.name) for tag in product.tags],
        media=[
            MediaItem(
                id=item.id,
                content_type=item.content_type,
                url=f"/api/v1/inventory/media/{item.id}",
            )
            for item in product.media
        ],
        category=category,
        unit=unit,
        purchase_price=decimal_to_str(product.purchase_price),
        selling_price=decimal_to_str(product.selling_price),
        opening_stock=decimal_to_str(product.opening_stock),
        current_stock=decimal_to_str(product.current_stock),
        low_stock_threshold=decimal_to_str(product.low_stock_threshold),
        track_inventory=product.track_inventory,
        hsn_code=product.hsn_code,
        gst_rate=None if product.gst_rate is None else format(product.gst_rate, "f"),
        status=status if status in {"active", "archived"} else "active",
        created_at=product.created_at,
        updated_at=product.updated_at,
    )


def list_result_to_response(result: ListProductsResult) -> ProductListResponse:
    return ProductListResponse(
        data=[product_to_response(product) for product in result.items],
        meta=PageMeta(page=result.page, page_size=result.page_size, total=result.total),
    )


def categories_to_response(categories: list[CategoryEntity]) -> CategoryListResponse:
    return CategoryListResponse(
        data=[CategorySummary(id=item.id, name=item.name) for item in categories]
    )


def units_to_response(units: list[UnitEntity]) -> UnitListResponse:
    return UnitListResponse(
        data=[UnitSummary(id=item.id, name=item.name, symbol=item.symbol) for item in units]
    )


def tags_to_response(tags: list[TagEntity]) -> TagListResponse:
    return TagListResponse(data=[TagSummary(id=item.id, name=item.name) for item in tags])


def category_entity_to_summary(category: CategoryEntity) -> CategorySummary:
    return CategorySummary(id=category.id, name=category.name)


def tag_entity_to_summary(tag: TagEntity) -> TagSummary:
    return TagSummary(id=tag.id, name=tag.name)


def _optional_decimal(value: str | None, field: str) -> Decimal | None:
    if value is None:
        return None
    cleaned = value.strip()
    if not cleaned:
        return None
    try:
        return Decimal(cleaned)
    except InvalidOperation as exc:
        raise DomainError(f"{field} is invalid") from exc