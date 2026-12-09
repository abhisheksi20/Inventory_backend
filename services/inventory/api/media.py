from __future__ import annotations

import secrets
from pathlib import Path
from uuid import UUID

from fastapi import APIRouter, File, Header, HTTPException, UploadFile
from fastapi.responses import FileResponse, RedirectResponse
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from services.inventory.core.config import Settings
from services.inventory.domain.errors import DomainError
from services.inventory.infrastructure.media.local_store import ImageStore
from services.inventory.infrastructure.repositories.sqlalchemy_product_repository import (
    SqlAlchemyProductRepository,
)


def media_router(
    settings: Settings,
    session_factory: async_sessionmaker[AsyncSession],
    store: ImageStore,
) -> APIRouter:
    router = APIRouter()

    def tenant_from_headers(token: str | None, tenant_id: str | None) -> UUID:
        expected = settings.internal_service_token
        if token is None or not secrets.compare_digest(token, expected):
            raise HTTPException(status_code=401, detail="unauthorized")
        if not tenant_id:
            raise HTTPException(status_code=422, detail="tenant is required")
        try:
            return UUID(tenant_id)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="tenant is invalid") from exc

    @router.post("/internal/products/{product_id}/media", status_code=201)
    async def upload_media(
        product_id: UUID,
        file: UploadFile = File(...),
        x_internal_token: str | None = Header(default=None),
        x_tenant_id: str | None = Header(default=None),
    ) -> dict[str, str]:
        tenant_id = tenant_from_headers(x_internal_token, x_tenant_id)
        data = await file.read()
        async with session_factory() as session:
            repository = SqlAlchemyProductRepository(session)
            try:
                media = await repository.add_media(tenant_id, product_id, data, store)
            except DomainError as exc:
                status = 404 if "not found" in exc.message else 422
                raise HTTPException(status_code=status, detail=exc.message) from exc
        return {"id": str(media.id), "content_type": media.content_type}

    @router.get("/internal/media/{media_id}", response_model=None)
    async def download_media(
        media_id: UUID,
        x_internal_token: str | None = Header(default=None),
        x_tenant_id: str | None = Header(default=None),
    ) -> FileResponse | RedirectResponse:
        tenant_id = tenant_from_headers(x_internal_token, x_tenant_id)
        async with session_factory() as session:
            repository = SqlAlchemyProductRepository(session)
            try:
                location, content_type = await repository.open_media(tenant_id, media_id, store)
            except DomainError as exc:
                raise HTTPException(status_code=404, detail=exc.message) from exc
        if location.startswith("https://"):
            return RedirectResponse(location)
        return FileResponse(Path(location), media_type=content_type)

    return router
