from services.inventory.domain.commands.create_product import CreateProductCommand
from services.inventory.domain.entities.product import Product
from services.inventory.domain.repositories.product_repository import ProductRepository


class CreateProductHandler:
    def __init__(self, products: ProductRepository) -> None:
        self._products = products

    async def execute(self, command: CreateProductCommand) -> Product:
        return await self._products.add(command)
