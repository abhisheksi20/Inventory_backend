from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from uuid import UUID

from services.inventory.domain.errors import DomainError

_QUANTUM = Decimal("0.0001")
_MAX_ABS = Decimal("100000000000000")
_MAX_NAME = 200
_MAX_SKU = 64
_MAX_BARCODE = 64
_MAX_DESCRIPTION = 4000
_MAX_NOTE = 4000


def _required_text(value: str, field: str, limit: int) -> str:
    cleaned = value.strip()
    if not cleaned:
        raise DomainError(f"{field} is required")
    if len(cleaned) > limit:
        raise DomainError(f"{field} must be at most {limit} characters")
    return cleaned


def _optional_text(value: str | None, field: str, limit: int) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    if not cleaned:
        return None
    if len(cleaned) > limit:
        raise DomainError(f"{field} must be at most {limit} characters")
    return cleaned


def _hsn(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    if not cleaned:
        return None
    if not cleaned.isdigit() or len(cleaned) not in {4, 6, 8}:
        raise DomainError("hsn must be 4, 6, or 8 digits")
    return cleaned


def _gst_rate(value: Decimal | None) -> Decimal | None:
    if value is None:
        return None
    if not value.is_finite() or value < 0 or value > 100:
        raise DomainError("gst rate must be between 0 and 100")
    quantized = value.quantize(Decimal("0.01"))
    if quantized != value:
        raise DomainError("gst rate must have at most 2 decimal places")
    return quantized


def _decimal(value: Decimal, field: str) -> Decimal:
    if not value.is_finite():
        raise DomainError(f"{field} is invalid")
    if value < 0:
        raise DomainError(f"{field} must be at least 0")
    quantized = value.quantize(_QUANTUM)
    if quantized != value:
        raise DomainError(f"{field} must have at most 4 decimal places")
    if quantized >= _MAX_ABS:
        raise DomainError(f"{field} is too large")
    return quantized


@dataclass(frozen=True)
class CreateProductCommand:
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
        name = _required_text(self.name, "name", _MAX_NAME)
        sku = _required_text(self.sku, "sku", _MAX_SKU)
        barcode = _optional_text(self.barcode, "barcode", _MAX_BARCODE)
        description = _optional_text(self.description, "description", _MAX_DESCRIPTION)
        note = _optional_text(self.note, "note", _MAX_NOTE)
        hsn_code = _hsn(self.hsn_code)
        gst_rate = _gst_rate(self.gst_rate)
        purchase_price = _decimal(self.purchase_price, "purchase_price")
        selling_price = _decimal(self.selling_price, "selling_price")
        opening_stock = _decimal(self.opening_stock, "opening_stock")
        low_stock_threshold = _decimal(self.low_stock_threshold, "low_stock_threshold")
        object.__setattr__(self, "name", name)
        object.__setattr__(self, "sku", sku)
        object.__setattr__(self, "barcode", barcode)
        object.__setattr__(self, "description", description)
        object.__setattr__(self, "note", note)
        object.__setattr__(self, "hsn_code", hsn_code)
        object.__setattr__(self, "gst_rate", gst_rate)
        object.__setattr__(self, "tag_ids", tuple(dict.fromkeys(self.tag_ids)))
        object.__setattr__(self, "purchase_price", purchase_price)
        object.__setattr__(self, "selling_price", selling_price)
        object.__setattr__(self, "opening_stock", opening_stock)
        object.__setattr__(self, "low_stock_threshold", low_stock_threshold)
