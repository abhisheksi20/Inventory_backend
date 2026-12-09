from __future__ import annotations

import secrets
from uuid import UUID, uuid4

from fastapi import APIRouter, FastAPI, File, Header, HTTPException, UploadFile
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from services.inventory.core.config import Settings
from services.inventory.domain.errors import DomainError
from services.inventory.domain.spreadsheet import parse_spreadsheet
from services.inventory.infrastructure.media.local_store import LocalMediaStore
from services.inventory.infrastructure.repositories.sqlalchemy_import_repository import (
    SqlAlchemyImportRepository,
)


def import_router(
    settings: Settings,
    session_factory: async_sessionmaker[AsyncSession],
    store: LocalMediaStore,
    http_app: FastAPI,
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

    @router.post("/internal/imports", status_code=202)
    async def accept_import(
        file: UploadFile = File(...),
        x_internal_token: str | None = Header(default=None),
        x_tenant_id: str | None = Header(default=None),
    ) -> dict[str, str]:
        tenant_id = tenant_from_headers(x_internal_token, x_tenant_id)
        data = await file.read()
        original_name = file.filename or "products.xlsx"
        try:
            parse_spreadsheet(data, original_name)
        except DomainError as exc:
            raise HTTPException(status_code=422, detail=exc.message) from exc

        job_id = uuid4()
        stored_name = store.save_incoming(tenant_id, job_id, data)
        async with session_factory() as session:
            jobs = SqlAlchemyImportRepository(session)
            try:
                await jobs.accept(job_id, tenant_id, stored_name, original_name)
            except Exception as exc:
                store.delete(stored_name)
                raise HTTPException(status_code=500, detail="import could not be saved") from exc
            publisher = http_app.state.upload_publisher
            if publisher is None:
                await jobs.fail(job_id, "import queue is unavailable")
                store.delete(stored_name)
                raise HTTPException(status_code=503, detail="import queue is unavailable")
            try:
                await publisher.enqueue(job_id)
            except Exception as exc:
                await jobs.fail(job_id, "import queue is unavailable")
                store.delete(stored_name)
                raise HTTPException(status_code=503, detail="import queue is unavailable") from exc
        return {"id": str(job_id), "status": "accepted"}

    return router
