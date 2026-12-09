from __future__ import annotations

from typing import Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from services.inventory.api.mappers import (
    categories_to_response,
    category_entity_to_summary,
    create_request_to_command,
    list_params_to_query,
    list_result_to_response,
    map_domain_error,
    name_to_category_command,
    name_to_tag_command,
    product_to_response,
    tag_entity_to_summary,
    tags_to_response,
    units_to_response,
    update_request_to_command,
)
from services.inventory.api.schemas import (
    CategoryListResponse,
    CategorySummary,
    CreateProductRequest,
    ListProductsParams,
    NameRequest,
    ProductListResponse,
    ProductResponse,
    TagListResponse,
    TagSummary,
    UnitListResponse,
)
from services.inventory.application.handlers.create_product import CreateProductHandler
from services.inventory.application.handlers.list_products import ListProductsHandler
from services.inventory.application.handlers.update_product import (
    GetProductHandler,
    UpdateProductHandler,
)
from services.inventory.infrastructure.repositories.sqlalchemy_product_repository import (
    SqlAlchemyProductRepository,
)


class CatalogApi(Protocol):
    async def list_products(
        self,
        tenant_id: UUID,
        params: ListProductsParams,
    ) -> ProductListResponse: ...

    async def get_product(self, tenant_id: UUID, product_id: UUID) -> ProductResponse: ...

    async def create_product(
        self,
        tenant_id: UUID,
        body: CreateProductRequest,
    ) -> ProductResponse: ...

    async def update_product(
        self,
        tenant_id: UUID,
        product_id: UUID,
        body: CreateProductRequest,
    ) -> ProductResponse: ...

    async def list_categories(self, tenant_id: UUID) -> CategoryListResponse: ...

    async def list_units(self, tenant_id: UUID) -> UnitListResponse: ...

    async def create_category(self, tenant_id: UUID, body: NameRequest) -> CategorySummary: ...

    async def create_tag(self, tenant_id: UUID, body: NameRequest) -> TagSummary: ...

    async def list_tags(self, tenant_id: UUID) -> TagListResponse: ...


class SqlCatalogApi:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def list_products(
        self,
        tenant_id: UUID,
        params: ListProductsParams,
    ) -> ProductListResponse:
        query = list_params_to_query(tenant_id, params)
        try:
            async with self._session_factory() as session:
                handler = ListProductsHandler(SqlAlchemyProductRepository(session))
                result = await handler.execute(query)
            return list_result_to_response(result)
        except Exception as exc:
            raise map_domain_error(exc) from exc

    async def get_product(self, tenant_id: UUID, product_id: UUID) -> ProductResponse:
        try:
            async with self._session_factory() as session:
                product = await GetProductHandler(SqlAlchemyProductRepository(session)).execute(
                    tenant_id,
                    product_id,
                )
            return product_to_response(product)
        except Exception as exc:
            raise map_domain_error(exc) from exc

    async def create_product(
        self,
        tenant_id: UUID,
        body: CreateProductRequest,
    ) -> ProductResponse:
        command = create_request_to_command(tenant_id, body)
        try:
            async with self._session_factory() as session:
                product = await CreateProductHandler(SqlAlchemyProductRepository(session)).execute(
                    command
                )
            return product_to_response(product)
        except Exception as exc:
            raise map_domain_error(exc) from exc

    async def update_product(
        self,
        tenant_id: UUID,
        product_id: UUID,
        body: CreateProductRequest,
    ) -> ProductResponse:
        command = update_request_to_command(tenant_id, product_id, body)
        try:
            async with self._session_factory() as session:
                product = await UpdateProductHandler(SqlAlchemyProductRepository(session)).execute(
                    command
                )
            return product_to_response(product)
        except Exception as exc:
            raise map_domain_error(exc) from exc

    async def list_categories(self, tenant_id: UUID) -> CategoryListResponse:
        try:
            async with self._session_factory() as session:
                categories = await SqlAlchemyProductRepository(session).list_categories(tenant_id)
            return categories_to_response(categories)
        except Exception as exc:
            raise map_domain_error(exc) from exc

    async def list_units(self, tenant_id: UUID) -> UnitListResponse:
        try:
            async with self._session_factory() as session:
                units = await SqlAlchemyProductRepository(session).list_units(tenant_id)
            return units_to_response(units)
        except Exception as exc:
            raise map_domain_error(exc) from exc

    async def create_category(self, tenant_id: UUID, body: NameRequest) -> CategorySummary:
        command = name_to_category_command(tenant_id, body)
        try:
            async with self._session_factory() as session:
                category = await SqlAlchemyProductRepository(session).add_category(command)
            return category_entity_to_summary(category)
        except Exception as exc:
            raise map_domain_error(exc) from exc

    async def create_tag(self, tenant_id: UUID, body: NameRequest) -> TagSummary:
        command = name_to_tag_command(tenant_id, body)
        try:
            async with self._session_factory() as session:
                tag = await SqlAlchemyProductRepository(session).add_tag(command)
            return tag_entity_to_summary(tag)
        except Exception as exc:
            raise map_domain_error(exc) from exc

    async def list_tags(self, tenant_id: UUID) -> TagListResponse:
        try:
            async with self._session_factory() as session:
                tags = await SqlAlchemyProductRepository(session).list_tags(tenant_id)
            return tags_to_response(tags)
        except Exception as exc:
            raise map_domain_error(exc) from exc