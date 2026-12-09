from __future__ import annotations

from typing import Protocol
from uuid import UUID

from services.inventory.domain.commands.create_product import CreateProductCommand
from services.inventory.domain.commands.update_product import UpdateProductCommand
from services.inventory.domain.entities.product import CategorySummary, Product, UnitSummary
from services.inventory.domain.queries.list_products import ListProductsQuery


class ProductRepository(Protocol):
    async def list_products(self, query: ListProductsQuery) -> tuple[list[Product], int]:
        """Return a page of products for the query tenant and the total count."""

    async def get(self, tenant_id: UUID, product_id: UUID) -> Product:
        """Return one product owned by the tenant."""

    async def add(self, command: CreateProductCommand) -> Product:
        """Insert a product for the command tenant and return the stored row."""

    async def update(self, command: UpdateProductCommand) -> Product:
        """Replace the editable fields of one product owned by the tenant."""

    async def list_categories(self, tenant_id: UUID) -> list[CategorySummary]:
        """Return categories owned by the tenant, ordered by name."""

    async def list_units(self, tenant_id: UUID) -> list[UnitSummary]:
        """Return units owned by the tenant, ordered by name."""
