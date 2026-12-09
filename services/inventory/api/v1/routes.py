from __future__ import annotations

from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID

import httpx
import redis.asyncio as redis
from fastapi import APIRouter, Depends, File, Query, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response, StreamingResponse
from pydantic import BaseModel

from services.bootstrap.config import Settings
from services.bootstrap.paths import REPO_ROOT
from services.bootstrap.dependencies import get_catalog_api, get_tenant_id
from services.bootstrap.errors import AppError
from services.inventory.api.schemas import (
    CategoryListResponse,
    CategorySummary,
    CreateProductRequest,
    DocumentConfirmRequest,
    DocumentConfirmResult,
    DocumentDraft,
    ImportAccepted,
    ListProductsParams,
    MediaItem,
    NameRequest,
    ProductListResponse,
    ProductResponse,
    TagListResponse,
    TagSummary,
    UnitListResponse,
)
from services.inventory.application.catalog_api import CatalogApi

router = APIRouter(prefix="/api/v1/inventory", tags=["inventory"])

PRODUCT_IMPORT_SAMPLE_PATH = REPO_ROOT / "docs" / "samples" / "product-import-sample.csv"


def build_list_params(
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
    search: Annotated[str | None, Query(max_length=200)] = None,
    category_id: Annotated[UUID | None, Query()] = None,
    status: Annotated[Literal["active", "archived", "all"], Query()] = "active",
    sort_by: Annotated[
        Literal["name", "sku", "created_at", "updated_at", "current_stock", "selling_price"],
        Query(),
    ] = "name",
    sort_order: Annotated[Literal["asc", "desc"], Query()] = "asc",
) -> ListProductsParams:
    cleaned = search.strip() if search else None
    return ListProductsParams(
        page=page,
        page_size=page_size,
        search=cleaned or None,
        category_id=category_id,
        status=status,
        sort_by=sort_by,
        sort_order=sort_order,
    )


@router.get("/products", response_model=ProductListResponse)
async def list_products(
    params: Annotated[ListProductsParams, Depends(build_list_params)],
    tenant_id: Annotated[UUID, Depends(get_tenant_id)],
    catalog: Annotated[CatalogApi, Depends(get_catalog_api)],
) -> ProductListResponse:
    return await catalog.list_products(tenant_id, params)


@router.get("/products/{product_id}", response_model=ProductResponse)
async def get_product(
    product_id: UUID,
    tenant_id: Annotated[UUID, Depends(get_tenant_id)],
    catalog: Annotated[CatalogApi, Depends(get_catalog_api)],
) -> ProductResponse:
    return await catalog.get_product(tenant_id, product_id)


@router.put("/products/{product_id}", response_model=ProductResponse)
async def update_product(
    product_id: UUID,
    body: CreateProductRequest,
    tenant_id: Annotated[UUID, Depends(get_tenant_id)],
    catalog: Annotated[CatalogApi, Depends(get_catalog_api)],
) -> ProductResponse:
    return await catalog.update_product(tenant_id, product_id, body)


@router.post("/products", response_model=ProductResponse, status_code=201)
async def create_product(
    body: CreateProductRequest,
    tenant_id: Annotated[UUID, Depends(get_tenant_id)],
    catalog: Annotated[CatalogApi, Depends(get_catalog_api)],
) -> ProductResponse:
    return await catalog.create_product(tenant_id, body)


@router.get("/categories", response_model=CategoryListResponse)
async def list_categories(
    tenant_id: Annotated[UUID, Depends(get_tenant_id)],
    catalog: Annotated[CatalogApi, Depends(get_catalog_api)],
) -> CategoryListResponse:
    return await catalog.list_categories(tenant_id)


@router.get("/units", response_model=UnitListResponse)
async def list_units(
    tenant_id: Annotated[UUID, Depends(get_tenant_id)],
    catalog: Annotated[CatalogApi, Depends(get_catalog_api)],
) -> UnitListResponse:
    return await catalog.list_units(tenant_id)


@router.post("/categories", response_model=CategorySummary, status_code=201)
async def create_category(
    body: NameRequest,
    tenant_id: Annotated[UUID, Depends(get_tenant_id)],
    catalog: Annotated[CatalogApi, Depends(get_catalog_api)],
) -> CategorySummary:
    return await catalog.create_category(tenant_id, body)


@router.get("/tags", response_model=TagListResponse)
async def list_tags(
    tenant_id: Annotated[UUID, Depends(get_tenant_id)],
    catalog: Annotated[CatalogApi, Depends(get_catalog_api)],
) -> TagListResponse:
    return await catalog.list_tags(tenant_id)


@router.post("/tags", response_model=TagSummary, status_code=201)
async def create_tag(
    body: NameRequest,
    tenant_id: Annotated[UUID, Depends(get_tenant_id)],
    catalog: Annotated[CatalogApi, Depends(get_catalog_api)],
) -> TagSummary:
    return await catalog.create_tag(tenant_id, body)


@router.post("/products/{product_id}/media", response_model=MediaItem, status_code=201)
async def upload_media(
    product_id: UUID,
    request: Request,
    tenant_id: Annotated[UUID, Depends(get_tenant_id)],
    file: Annotated[UploadFile, File()],
) -> MediaItem:
    data = await file.read()
    settings: Settings = request.app.state.settings
    async with httpx.AsyncClient(timeout=30) as client:
        response = await client.post(
            f"{settings.inventory_http_base_url}/internal/products/{product_id}/media",
            headers=_internal_headers(settings, tenant_id),
            files={
                "file": (
                    file.filename or "image",
                    data,
                    file.content_type or "application/octet-stream",
                )
            },
        )
    body = _inventory_json(response)
    return MediaItem(
        id=UUID(str(body["id"])),
        content_type=str(body["content_type"]),
        url=f"/api/v1/inventory/media/{body['id']}",
    )


@router.post("/documents", response_model=DocumentDraft)
async def read_document(
    request: Request,
    tenant_id: Annotated[UUID, Depends(get_tenant_id)],
    file: Annotated[UploadFile, File()],
) -> DocumentDraft:
    data = await file.read()
    settings: Settings = request.app.state.settings
    async with httpx.AsyncClient(timeout=90) as client:
        response = await client.post(
            f"{settings.inventory_http_base_url}/internal/documents",
            headers=_internal_headers(settings, tenant_id),
            files={
                "file": (
                    file.filename or "document",
                    data,
                    file.content_type or "application/octet-stream",
                )
            },
        )
    return DocumentDraft.model_validate(_inventory_json(response))


@router.post("/documents/confirm", response_model=DocumentConfirmResult)
async def confirm_document(
    body: DocumentConfirmRequest,
    request: Request,
    tenant_id: Annotated[UUID, Depends(get_tenant_id)],
) -> DocumentConfirmResult:
    settings: Settings = request.app.state.settings
    async with httpx.AsyncClient(timeout=30) as client:
        response = await client.post(
            f"{settings.inventory_http_base_url}/internal/documents/confirm",
            headers=_internal_headers(settings, tenant_id),
            json=body.model_dump(mode="json"),
        )
    return DocumentConfirmResult.model_validate(_inventory_json(response))


class StockCountBody(BaseModel):
    product_id: UUID
    counted: str
    reason: str = ""


@router.get("/low-stock")
async def low_stock(
    request: Request,
    tenant_id: Annotated[UUID, Depends(get_tenant_id)],
) -> JSONResponse:
    settings: Settings = request.app.state.settings
    async with httpx.AsyncClient(timeout=15) as client:
        response = await client.get(
            f"{settings.inventory_http_base_url}/internal/stock/low",
            headers=_internal_headers(settings, tenant_id),
        )
    return JSONResponse(content=_inventory_json(response))


@router.post("/stock-counts")
async def stock_count(
    body: StockCountBody,
    request: Request,
    tenant_id: Annotated[UUID, Depends(get_tenant_id)],
) -> JSONResponse:
    settings: Settings = request.app.state.settings
    async with httpx.AsyncClient(timeout=15) as client:
        response = await client.post(
            f"{settings.inventory_http_base_url}/internal/stock/counts",
            headers=_internal_headers(settings, tenant_id),
            json=body.model_dump(mode="json"),
        )
    return JSONResponse(content=_inventory_json(response))


@router.get("/imports/sample")
async def download_import_sample(
    tenant_id: Annotated[UUID, Depends(get_tenant_id)],
) -> FileResponse:
    del tenant_id
    path = Path(PRODUCT_IMPORT_SAMPLE_PATH)
    if not path.is_file():
        raise AppError(
            code="NOT_FOUND",
            message="Product import sample is unavailable",
            status_code=404,
        )
    return FileResponse(
        path,
        media_type="text/csv; charset=utf-8",
        filename="product-import-sample.csv",
    )


@router.post("/imports", response_model=ImportAccepted, status_code=202)
async def import_products(
    request: Request,
    tenant_id: Annotated[UUID, Depends(get_tenant_id)],
    file: Annotated[UploadFile, File()],
) -> ImportAccepted:
    data = await file.read()
    settings: Settings = request.app.state.settings
    async with httpx.AsyncClient(timeout=30) as client:
        response = await client.post(
            f"{settings.inventory_http_base_url}/internal/imports",
            headers=_internal_headers(settings, tenant_id),
            files={
                "file": (
                    file.filename or "products.xlsx",
                    data,
                    file.content_type or "text/csv",
                )
            },
        )
    body = _inventory_json(response)
    return ImportAccepted(id=UUID(str(body["id"])), status="accepted")


@router.get("/imports/events")
async def import_events(
    request: Request,
    tenant_id: Annotated[UUID, Depends(get_tenant_id)],
) -> StreamingResponse:
    settings: Settings = request.app.state.settings
    channel_name = f"tenant:{tenant_id}:imports"

    async def events():
        client = redis.from_url(settings.redis_url, decode_responses=True)
        pubsub = client.pubsub()
        await pubsub.subscribe(channel_name)
        try:
            yield ": connected\n\n"
            while not await request.is_disconnected():
                message = await pubsub.get_message(
                    ignore_subscribe_messages=True,
                    timeout=15.0,
                )
                if message is None or message.get("type") != "message":
                    yield ": keepalive\n\n"
                    continue
                data = message.get("data")
                if isinstance(data, str):
                    yield f"event: import\ndata: {data}\n\n"
        finally:
            await pubsub.unsubscribe(channel_name)
            await pubsub.aclose()
            await client.aclose()

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/media/{media_id}")
async def download_media(
    media_id: UUID,
    request: Request,
    tenant_id: Annotated[UUID, Depends(get_tenant_id)],
) -> Response:
    settings: Settings = request.app.state.settings
    async with httpx.AsyncClient(timeout=30, follow_redirects=False) as client:
        response = await client.get(
            f"{settings.inventory_http_base_url}/internal/media/{media_id}",
            headers=_internal_headers(settings, tenant_id),
        )
    if response.is_redirect:
        location = response.headers.get("location")
        if location:
            return RedirectResponse(location, status_code=response.status_code)
    if response.is_success:
        media_type = response.headers.get("content-type", "application/octet-stream")
        return Response(content=response.content, media_type=media_type)
    _inventory_json(response)
    raise AppError(code="UPSTREAM_ERROR", message="Inventory request failed", status_code=502)


def _internal_headers(settings: Settings, tenant_id: UUID) -> dict[str, str]:
    return {
        "x-internal-token": settings.internal_service_token,
        "x-tenant-id": str(tenant_id),
    }


def _inventory_json(response: httpx.Response) -> dict:
    if response.is_success:
        body = response.json()
        if isinstance(body, dict):
            return body
        raise AppError(code="UPSTREAM_ERROR", message="Inventory request failed", status_code=502)
    detail = "Inventory request was rejected"
    try:
        payload = response.json()
        if isinstance(payload, dict) and isinstance(payload.get("detail"), str):
            detail = payload["detail"]
    except ValueError:
        detail = "Inventory request was rejected"
    status = response.status_code if response.status_code < 500 else 502
    code = {
        401: "UNAUTHENTICATED",
        404: "NOT_FOUND",
        409: "CONFLICT",
        422: "VALIDATION_ERROR",
    }.get(status, "UPSTREAM_ERROR")
    raise AppError(code=code, message=detail, status_code=status)