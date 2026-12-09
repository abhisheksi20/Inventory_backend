from __future__ import annotations

import secrets
from decimal import Decimal
from uuid import UUID

from fastapi import APIRouter, File, Header, HTTPException, UploadFile
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from services.inventory.core.config import Settings
from services.inventory.domain.document_capture import (
    CatalogName,
    instructions_from_rows,
    match_catalog,
    parse_document_text,
    suggest_sku,
)
from services.inventory.domain.errors import ConflictError, DomainError
from services.inventory.infrastructure.documents.reader import read_document
from services.inventory.infrastructure.repositories.sqlalchemy_product_repository import (
    SqlAlchemyProductRepository,
)


class ConfirmPayload(BaseModel):
    rows: list[dict[str, object]]


def document_router(
    settings: Settings,
    session_factory: async_sessionmaker[AsyncSession],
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

    @router.post("/internal/documents")
    async def read_capture(
        file: UploadFile = File(...),
        x_internal_token: str | None = Header(default=None),
        x_tenant_id: str | None = Header(default=None),
    ) -> dict[str, list[dict[str, object]]]:
        tenant_id = tenant_from_headers(x_internal_token, x_tenant_id)
        data = await file.read()
        try:
            text = read_document(data)
            parsed = parse_document_text(text)
        except DomainError as exc:
            raise HTTPException(status_code=422, detail=exc.message) from exc
        async with session_factory() as session:
            repository = SqlAlchemyProductRepository(session)
            catalog = [
                CatalogName(item_id, name, sku)
                for item_id, name, sku in await repository.list_active_names(tenant_id)
            ]
        taken = {item.sku for item in catalog}
        rows: list[dict[str, object]] = []
        for line in parsed:
            match = match_catalog(line.name, catalog)
            sku = suggest_sku(line.name, taken)
            taken.add(sku)
            rows.append(
                {
                    "name": line.name,
                    "quantity": _decimal(line.quantity),
                    "purchase_price": _decimal(line.purchase_price or Decimal("0")),
                    "selling_price": "0.0000",
                    "sku": sku,
                    "match": None
                    if match is None
                    else {"id": str(match.id), "name": match.name, "sku": match.sku},
                }
            )
        return {"rows": rows}

    @router.post("/internal/documents/confirm")
    async def confirm_capture(
        body: ConfirmPayload,
        x_internal_token: str | None = Header(default=None),
        x_tenant_id: str | None = Header(default=None),
    ) -> dict[str, int]:
        tenant_id = tenant_from_headers(x_internal_token, x_tenant_id)
        raw_rows = body.rows
        try:
            instructions = instructions_from_rows(raw_rows)
        except DomainError as exc:
            raise HTTPException(status_code=422, detail=exc.message) from exc
        async with session_factory() as session:
            repository = SqlAlchemyProductRepository(session)
            try:
                created, stocked = await repository.apply_capture(tenant_id, instructions)
            except ConflictError as exc:
                raise HTTPException(status_code=409, detail=exc.message) from exc
            except DomainError as exc:
                raise HTTPException(status_code=422, detail=exc.message) from exc
        return {"created_count": created, "stocked_count": stocked}

    return router


def _decimal(value: Decimal) -> str:
    return f"{value.quantize(Decimal('0.0001'))}"
