from services.inventory.domain.queries.list_products import ListProductsQuery, ListProductsResult
from services.inventory.domain.repositories.product_repository import ProductRepository


class ListProductsHandler:
    def __init__(self, products: ProductRepository) -> None:
        self._products = products

    async def execute(self, query: ListProductsQuery) -> ListProductsResult:
        items, total = await self._products.list_products(query)
        return ListProductsResult(
            items=items,
            page=query.page,
            page_size=query.page_size,
            total=total,
        )
