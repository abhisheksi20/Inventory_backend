from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from uuid import UUID

from services.inventory.domain.entities.product import Product
from services.inventory.domain.errors import DomainError

MAX_PAGE_SIZE = 100
MAX_SEARCH_LENGTH = 200


class StatusFilter(StrEnum):
    ACTIVE = "active"
    ARCHIVED = "archived"
    ALL = "all"


class SortField(StrEnum):
    NAME = "name"
    SKU = "sku"
    CREATED_AT = "created_at"
    UPDATED_AT = "updated_at"
    CURRENT_STOCK = "current_stock"
    SELLING_PRICE = "selling_price"


class SortOrder(StrEnum):
    ASC = "asc"
    DESC = "desc"


@dataclass(frozen=True)
class ListProductsQuery:
    tenant_id: UUID
    page: int
    page_size: int
    search: str | None
    category_id: UUID | None
    status: StatusFilter
    sort_by: SortField
    sort_order: SortOrder

    def __post_init__(self) -> None:
        if self.page < 1:
            raise DomainError("page must be at least 1")
        if self.page_size < 1 or self.page_size > MAX_PAGE_SIZE:
            raise DomainError(f"page_size must be between 1 and {MAX_PAGE_SIZE}")
        if self.search is not None and len(self.search) > MAX_SEARCH_LENGTH:
            raise DomainError(f"search must be at most {MAX_SEARCH_LENGTH} characters")


@dataclass(frozen=True)
class ListProductsResult:
    items: list[Product]
    page: int
    page_size: int
    total: int
