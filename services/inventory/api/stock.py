from __future__ import annotations

import secrets
from decimal import Decimal, InvalidOperation
from uuid import UUID

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from services.inventory.core.config import Settings
from services.inventory.domain.errors import DomainError
from services.inventory.infrastructure.repositories.sqlalchemy_product_repository import (
    SqlAlchemyProductRepository,
)


class PurchaseLine(BaseModel):
    product_id: UUID
    quantity: str
    purchase_price: str = "0"


class PurchasePayload(BaseModel):
    purchase_id: UUID
    lines: list[PurchaseLine]


class ReturnLine(BaseModel):
    product_id: UUID
    quantity: str


class ReturnPayload(BaseModel):
    return_id: UUID
    lines: list[ReturnLine]


class CountPayload(BaseModel):
    product_id: UUID
    counted: str
    reason: str = ""


def stock_router(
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

    @router.post("/internal/stock/purchases")
    async def receive_purchase(
        body: PurchasePayload,
        x_internal_token: str | None = Header(default=None),
        x_tenant_id: str | None = Header(default=None),
    ) -> dict[str, bool]:
        tenant_id = tenant_from_headers(x_internal_token, x_tenant_id)
        lines = [
            (
                line.product_id,
                _decimal(line.quantity, "quantity"),
                _decimal(line.purchase_price, "rate"),
            )
            for line in body.lines
        ]
        return await _apply(
            session_factory,
            tenant_id,
            lambda repo: repo.record_purchase(tenant_id, body.purchase_id, lines),
        )

    @router.post("/internal/stock/purchases/{purchase_id}/restore")
    async def restore_purchase(
        purchase_id: UUID,
        x_internal_token: str | None = Header(default=None),
        x_tenant_id: str | None = Header(default=None),
    ) -> dict[str, bool]:
        tenant_id = tenant_from_headers(x_internal_token, x_tenant_id)
        return await _apply(
            session_factory,
            tenant_id,
            lambda repo: repo.restore_purchase(tenant_id, purchase_id),
        )

    @router.post("/internal/stock/returns")
    async def receive_return(
        body: ReturnPayload,
        x_internal_token: str | None = Header(default=None),
        x_tenant_id: str | None = Header(default=None),
    ) -> dict[str, bool]:
        tenant_id = tenant_from_headers(x_internal_token, x_tenant_id)
        lines = [(line.product_id, _decimal(line.quantity, "quantity")) for line in body.lines]
        return await _apply(
            session_factory,
            tenant_id,
            lambda repo: repo.record_return(tenant_id, body.return_id, lines),
        )

    @router.post("/internal/stock/counts")
    async def count_stock(
        body: CountPayload,
        x_internal_token: str | None = Header(default=None),
        x_tenant_id: str | None = Header(default=None),
    ) -> dict[str, str]:
        tenant_id = tenant_from_headers(x_internal_token, x_tenant_id)
        reason = body.reason.strip()
        if len(reason) > 200:
            raise HTTPException(status_code=422, detail="reason must be at most 200 characters")
        counted = _decimal(body.counted, "counted quantity")
        try:
            async with session_factory() as session:
                previous, delta = await SqlAlchemyProductRepository(session).count_stock(
                    tenant_id,
                    body.product_id,
                    counted,
                    reason,
                )
        except DomainError as exc:
            raise HTTPException(status_code=422, detail=exc.message) from exc
        return {
            "product_id": str(body.product_id),
            "previous": format(previous, "f"),
            "counted": format(counted, "f"),
            "delta": format(delta, "f"),
        }

    @router.get("/internal/stock/low")
    async def low_stock(
        x_internal_token: str | None = Header(default=None),
        x_tenant_id: str | None = Header(default=None),
    ) -> dict[str, list[dict[str, str]]]:
        tenant_id = tenant_from_headers(x_internal_token, x_tenant_id)
        async with session_factory() as session:
            rows = await SqlAlchemyProductRepository(session).list_low_stock(tenant_id)
        return {
            "data": [
                {
                    "id": str(row.id),
                    "name": row.name,
                    "sku": row.sku,
                    "current_stock": format(row.current_stock, "f"),
                    "low_stock_threshold": format(row.low_stock_threshold, "f"),
                }
                for row in rows
            ]
        }

    return router


def _decimal(value: str, field: str) -> Decimal:
    try:
        parsed = Decimal(value)
    except InvalidOperation as exc:
        raise HTTPException(status_code=422, detail=f"{field} is invalid") from exc
    quantized = parsed.quantize(Decimal("0.0001"))
    if quantized != parsed:
        raise HTTPException(status_code=422, detail=f"{field} must have at most 4 decimal places")
    return quantized


async def _apply(session_factory, tenant_id: UUID, action) -> dict[str, bool]:
    del tenant_id
    try:
        async with session_factory() as session:
            created = await action(SqlAlchemyProductRepository(session))
    except DomainError as exc:
        raise HTTPException(status_code=422, detail=exc.message) from exc
    return {"already_applied": not created}
