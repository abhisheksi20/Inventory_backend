from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

logger = logging.getLogger(__name__)


async def check_database(engine: AsyncEngine) -> None:
    async with engine.connect() as connection:
        await connection.execute(text("SELECT 1"))


async def check_redis(client: Redis) -> None:
    await client.ping()


def create_http_app(
    readiness: Callable[[], Awaitable[dict[str, str]]],
) -> FastAPI:
    app = FastAPI(title="Inventory Service", docs_url=None, redoc_url=None)

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/ready")
    async def ready() -> JSONResponse:
        checks = await readiness()
        healthy = all(value == "ok" for value in checks.values())
        body = {"status": "ok" if healthy else "unavailable", "checks": checks}
        return JSONResponse(status_code=200 if healthy else 503, content=body)

    return app


def build_readiness(
    engine: AsyncEngine, redis_client: Redis
) -> Callable[[], Awaitable[dict[str, str]]]:
    async def readiness() -> dict[str, str]:
        checks = {"database": "ok", "redis": "ok"}
        try:
            await check_database(engine)
        except Exception:
            logger.exception("database readiness failed")
            checks["database"] = "error"
        try:
            await check_redis(redis_client)
        except Exception:
            logger.exception("redis readiness failed")
            checks["redis"] = "error"
        return checks

    return readiness
