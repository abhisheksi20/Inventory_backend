from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from services.inventory.infrastructure.database.models import ImportJobModel


class SqlAlchemyImportRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def accept(
        self,
        job_id: UUID,
        tenant_id: UUID,
        stored_name: str,
        original_name: str,
    ) -> None:
        now = datetime.now(UTC)
        self._session.add(
            ImportJobModel(
                id=job_id,
                tenant_id=tenant_id,
                status="accepted",
                stored_name=stored_name,
                original_name=original_name[:255],
                created_count=0,
                error_message=None,
                attempts=0,
                created_at=now,
                updated_at=now,
            )
        )
        await self._session.commit()

    async def get(self, job_id: UUID) -> ImportJobModel | None:
        return await self._session.get(ImportJobModel, job_id)

    async def complete(self, job_id: UUID, created_count: int) -> None:
        job = await self._session.get(ImportJobModel, job_id)
        if job is None or job.status != "accepted":
            return
        job.status = "completed"
        job.created_count = created_count
        job.updated_at = datetime.now(UTC)
        await self._session.commit()

    async def fail(self, job_id: UUID, message: str) -> None:
        job = await self._session.get(ImportJobModel, job_id)
        if job is None or job.status in {"completed", "failed"}:
            return
        job.status = "failed"
        job.error_message = message[:500]
        job.updated_at = datetime.now(UTC)
        await self._session.commit()

    async def record_attempt(self, job_id: UUID, attempts: int) -> None:
        job = await self._session.get(ImportJobModel, job_id)
        if job is None or job.status != "accepted":
            return
        job.attempts = attempts
        job.updated_at = datetime.now(UTC)
        await self._session.commit()
