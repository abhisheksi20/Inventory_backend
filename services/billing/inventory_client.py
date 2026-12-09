from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from services.inventory.application.handlers.update_product import GetProductHandler
from services.inventory.domain.errors import DomainError
from services.inventory.infrastructure.repositories.sqlalchemy_product_repository import (
    SqlAlchemyProductRepository,
)


class InventoryError(Exception):
    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


@dataclass(frozen=True)
class ProductSnapshot:
    name: str
    sku: str
    hsn_code: str
    selling_price: Decimal
    gst_rate: Decimal | None


class InventoryClient:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def get_product(self, tenant_id: UUID, product_id: UUID) -> ProductSnapshot:
        try:
            async with self._session_factory() as session:
                product = await GetProductHandler(SqlAlchemyProductRepository(session)).execute(
                    tenant_id,
                    product_id,
                )
        except DomainError as exc:
            raise InventoryError(exc.message) from exc
        hsn = product.hsn_code or ""
        return ProductSnapshot(
            name=product.name,
            sku=product.sku,
            hsn_code=hsn,
            selling_price=product.selling_price,
            gst_rate=product.gst_rate,
        )

    async def record_sale(
        self,
        tenant_id: UUID,
        bill_id: UUID,
        lines: list[tuple[UUID, Decimal]],
    ) -> None:
        await self._run(
            tenant_id,
            lambda repo: repo.record_sale(tenant_id, bill_id, lines),
        )

    async def restore_sale(self, tenant_id: UUID, bill_id: UUID) -> None:
        await self._run(
            tenant_id,
            lambda repo: repo.restore_sale(tenant_id, bill_id),
        )

    async def record_purchase(
        self,
        tenant_id: UUID,
        purchase_id: UUID,
        lines: list[tuple[UUID, Decimal, Decimal]],
    ) -> None:
        await self._run(
            tenant_id,
            lambda repo: repo.record_purchase(tenant_id, purchase_id, lines),
        )

    async def restore_purchase(self, tenant_id: UUID, purchase_id: UUID) -> None:
        await self._run(
            tenant_id,
            lambda repo: repo.restore_purchase(tenant_id, purchase_id),
        )

    async def record_return(
        self,
        tenant_id: UUID,
        return_id: UUID,
        lines: list[tuple[UUID, Decimal]],
    ) -> None:
        await self._run(
            tenant_id,
            lambda repo: repo.record_return(tenant_id, return_id, lines),
        )

    async def _run(self, tenant_id: UUID, action) -> None:
        del tenant_id
        try:
            async with self._session_factory() as session:
                await action(SqlAlchemyProductRepository(session))
        except DomainError as exc:
            raise InventoryError(exc.message) from exc