from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from uuid import UUID

from services.inventory.domain.commands.create_product import CreateProductCommand


@dataclass(frozen=True)
class UpdateProductCommand:
    product_id: UUID
    tenant_id: UUID
    name: str
    sku: str
    barcode: str | None
    description: str | None
    category_id: UUID | None
    unit_id: UUID | None
    purchase_price: Decimal
    selling_price: Decimal
    opening_stock: Decimal
    low_stock_threshold: Decimal
    track_inventory: bool
    note: str | None = None
    tag_ids: tuple[UUID, ...] = ()
    hsn_code: str | None = None
    gst_rate: Decimal | None = None

    def __post_init__(self) -> None:
        normalized = CreateProductCommand(
            tenant_id=self.tenant_id,
            name=self.name,
            sku=self.sku,
            barcode=self.barcode,
            description=self.description,
            category_id=self.category_id,
            unit_id=self.unit_id,
            purchase_price=self.purchase_price,
            selling_price=self.selling_price,
            opening_stock=self.opening_stock,
            low_stock_threshold=self.low_stock_threshold,
            track_inventory=self.track_inventory,
            note=self.note,
            tag_ids=self.tag_ids,
            hsn_code=self.hsn_code,
            gst_rate=self.gst_rate,
        )
        object.__setattr__(self, "name", normalized.name)
        object.__setattr__(self, "sku", normalized.sku)
        object.__setattr__(self, "barcode", normalized.barcode)
        object.__setattr__(self, "description", normalized.description)
        object.__setattr__(self, "note", normalized.note)
        object.__setattr__(self, "tag_ids", normalized.tag_ids)
        object.__setattr__(self, "purchase_price", normalized.purchase_price)
        object.__setattr__(self, "selling_price", normalized.selling_price)
        object.__setattr__(self, "opening_stock", normalized.opening_stock)
        object.__setattr__(self, "low_stock_threshold", normalized.low_stock_threshold)
        object.__setattr__(self, "hsn_code", normalized.hsn_code)
        object.__setattr__(self, "gst_rate", normalized.gst_rate)
