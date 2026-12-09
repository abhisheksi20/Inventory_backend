import pytest
from httpx import ASGITransport, AsyncClient

from services.inventory.api.health import create_http_app


@pytest.mark.asyncio
async def test_health() -> None:
    app = create_http_app(readiness=lambda: _ready())
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://inventory") as client:
        response = await client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


@pytest.mark.asyncio
async def test_ready_failure() -> None:
    async def readiness() -> dict[str, str]:
        return {"database": "error", "redis": "ok"}

    app = create_http_app(readiness)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://inventory") as client:
        response = await client.get("/ready")
    assert response.status_code == 503
    assert response.json()["checks"]["database"] == "error"


async def _ready() -> dict[str, str]:
    return {"database": "ok", "redis": "ok"}
