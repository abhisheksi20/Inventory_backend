from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable

from fastapi import APIRouter
from fastapi.responses import JSONResponse

logger = logging.getLogger(__name__)


def install_health_routes(
    readyz: Callable[[], Awaitable[dict[str, str]]],
) -> APIRouter:
    health = APIRouter(tags=["health"])

    @health.get("/health")
    async def healthcheck() -> dict[str, str]:
        return {"status": "ok"}

    @health.get("/ready")
    async def ready() -> JSONResponse:
        try:
            checks = await readyz()
        except Exception:
            logger.exception("readiness check failed")
            checks = {"service": "error"}
        healthy = all(value == "ok" for value in checks.values())
        body = {"status": "ok" if healthy else "unavailable", "checks": checks}
        return JSONResponse(status_code=200 if healthy else 503, content=body)

    return health
