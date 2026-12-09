from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator


class ListProductsParams(BaseModel):
    page: int = Field(ge=1)
    page_size: int = Field(ge=1, le=100)
    search: str | None = Field(default=None, max_length=200)
    category_id: UUID | None = None
    status: Literal["active", "archived", "all"] = "active"
    sort_by: Literal[
        "name",
        "sku",
        "created_at",
        "updated_at",
        "current_stock",
        "selling_price",
    ] = "name"
    sort_order: Literal["asc", "desc"] = "asc"


class CategorySummary(BaseModel):
    id: UUID
    name: str


class UnitSummary(BaseModel):
    id: UUID
    name: str
    symbol: str


class TagSummary(BaseModel):
    id: UUID
    name: str


class MediaItem(BaseModel):
    id: UUID
    content_type: str
    url: str


class ImportAccepted(BaseModel):
    id: UUID
    status: Literal["accepted"]


class ProductResponse(BaseModel):
    id: UUID
    name: str
    sku: str
    barcode: str | None
    description: str | None
    note: str | None = None
    tags: list[TagSummary] = Field(default_factory=list)
    media: list[MediaItem] = Field(default_factory=list)
    category: CategorySummary | None
    unit: UnitSummary | None
    purchase_price: str
    selling_price: str
    opening_stock: str
    current_stock: str
    low_stock_threshold: str
    track_inventory: bool
    hsn_code: str | None = None
    gst_rate: str | None = None
    status: Literal["active", "archived"]
    created_at: datetime
    updated_at: datetime


class PageMeta(BaseModel):
    page: int
    page_size: int
    total: int


class ProductListResponse(BaseModel):
    data: list[ProductResponse]
    meta: PageMeta


class CategoryListResponse(BaseModel):
    data: list[CategorySummary]


class UnitListResponse(BaseModel):
    data: list[UnitSummary]


class TagListResponse(BaseModel):
    data: list[TagSummary]


class NameRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)

    @field_validator("name", mode="before")
    @classmethod
    def strip_name(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip()
        return value


_DECIMAL = r"^(?:0|[1-9]\d*)(?:\.\d{1,4})?$"


class CreateProductRequest(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    sku: str = Field(min_length=1, max_length=64)
    barcode: str | None = Field(default=None, max_length=64)
    description: str | None = Field(default=None, max_length=4000)
    category_id: UUID | None = None
    unit_id: UUID | None = None
    purchase_price: str = Field(pattern=_DECIMAL)
    selling_price: str = Field(pattern=_DECIMAL)
    opening_stock: str = Field(pattern=_DECIMAL)
    low_stock_threshold: str = Field(pattern=_DECIMAL)
    track_inventory: bool = True
    note: str | None = Field(default=None, max_length=4000)
    tag_ids: list[UUID] = Field(default_factory=list)
    hsn_code: str | None = Field(default=None, max_length=8)
    gst_rate: str | None = Field(default=None, max_length=8)

    @field_validator("name", "sku", mode="before")
    @classmethod
    def strip_required(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip()
        return value

    @field_validator("barcode", "description", "note", "hsn_code", "gst_rate", mode="before")
    @classmethod
    def strip_optional(cls, value: object) -> object:
        if not isinstance(value, str):
            return value
        cleaned = value.strip()
        return cleaned or None


class DocumentMatch(BaseModel):
    id: UUID
    name: str
    sku: str


class DocumentRow(BaseModel):
    name: str
    quantity: str
    purchase_price: str
    selling_price: str
    sku: str
    match: DocumentMatch | None = None


class DocumentDraft(BaseModel):
    rows: list[DocumentRow]


class DocumentConfirmRow(BaseModel):
    action: Literal["create", "add_stock", "skip"]
    name: str = ""
    sku: str = ""
    product_id: UUID | None = None
    quantity: str = "0"
    purchase_price: str = "0"
    selling_price: str = "0"


class DocumentConfirmRequest(BaseModel):
    rows: list[DocumentConfirmRow] = Field(max_length=80)


class DocumentConfirmResult(BaseModel):
    created_count: int
    stocked_count: int
