from __future__ import annotations

import json
from typing import Any
from uuid import UUID


class RedisUploadEvents:
    def __init__(self, client: Any) -> None:
        self._client = client

    async def publish(self, tenant_id: UUID, payload: dict[str, str | int | None]) -> None:
        await self._client.publish(f"tenant:{tenant_id}:imports", json.dumps(payload))
