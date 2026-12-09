from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from uuid import UUID


class ProductStatus(StrEnum):
    ACTIVE = "active"
    ARCHIVED = "archived"


class MovementType(StrEnum):
    OPENING = "opening"
    ADJUSTMENT = "adjustment"
    PURCHASE = "purchase"
    SALE = "sale"


@dataclass(frozen=True)
class CategorySummary:
    id: UUID
    name: str


@dataclass(frozen=True)
class UnitSummary:
    id: UUID
    name: str
    symbol: str


@dataclass(frozen=True)
class TagSummary:
    id: UUID
    name: str


@dataclass(frozen=True)
class MediaSummary:
    id: UUID
    content_type: str


@dataclass(frozen=True)
class Product:
    id: UUID
    tenant_id: UUID
    name: str
    sku: str
    barcode: str | None
    description: str | None
    note: str | None
    tags: tuple[TagSummary, ...]
    media: tuple[MediaSummary, ...]
    category: CategorySummary | None
    unit: UnitSummary | None
    purchase_price: Decimal
    selling_price: Decimal
    opening_stock: Decimal
    current_stock: Decimal
    low_stock_threshold: Decimal
    track_inventory: bool
    status: ProductStatus
    created_at: datetime
    updated_at: datetime
    hsn_code: str | None = None
    gst_rate: Decimal | None = None


@dataclass(frozen=True)
class InventoryMovement:
    id: UUID
    tenant_id: UUID
    product_id: UUID
    movement_type: MovementType
    quantity_delta: Decimal
    created_at: datetime
