from uuid import UUID

from services.inventory.domain.commands.update_product import UpdateProductCommand
from services.inventory.domain.entities.product import Product
from services.inventory.domain.repositories.product_repository import ProductRepository


class GetProductHandler:
    def __init__(self, products: ProductRepository) -> None:
        self._products = products

    async def execute(self, tenant_id: UUID, product_id: UUID) -> Product:
        return await self._products.get(tenant_id, product_id)


class UpdateProductHandler:
    def __init__(self, products: ProductRepository) -> None:
        self._products = products

    async def execute(self, command: UpdateProductCommand) -> Product:
        return await self._products.update(command)
