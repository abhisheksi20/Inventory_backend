from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from services.inventory.domain.spreadsheet import commands_for_rows, parse_spreadsheet
from services.inventory.domain.uploads import next_attempt
from services.inventory.infrastructure.media.local_store import LocalMediaStore
from services.inventory.infrastructure.repositories.sqlalchemy_import_repository import (
    SqlAlchemyImportRepository,
)
from services.inventory.infrastructure.repositories.sqlalchemy_product_repository import (
    SqlAlchemyProductRepository,
)

Payload = dict[str, str | int | None]


class ImportEvents(Protocol):
    async def publish(self, tenant_id: UUID, payload: Payload) -> None: ...


@dataclass(frozen=True)
class ProcessDecision:
    retry_ms: int | None = None


def _category_names_from_rows(rows: list[dict[str, str]]) -> list[str]:
    seen: dict[str, str] = {}
    for row in rows:
        name = row.get("category", "").strip()
        if not name:
            continue
        seen.setdefault(name.casefold(), name)
    return list(seen.values())


def _event(
    job_id: UUID,
    status: str,
    created_count: int,
    message: str | None,
    skipped_count: int = 0,
) -> Payload:
    return {
        "job_id": str(job_id),
        "status": status,
        "created_count": created_count,
        "skipped_count": skipped_count,
        "message": message,
    }


async def process_import_job(
    session: AsyncSession,
    store: LocalMediaStore,
    events: ImportEvents,
    job_id: UUID,
) -> ProcessDecision:
    jobs = SqlAlchemyImportRepository(session)
    products = SqlAlchemyProductRepository(session)
    job = await jobs.get(job_id)
    if job is None or job.status == "failed":
        return ProcessDecision()

    tenant_id = job.tenant_id
    stored_name = job.stored_name
    original_name = job.original_name
    attempts = job.attempts
    if job.status == "completed":
        await events.publish(
            tenant_id,
            _event(job_id, "completed", job.created_count, None),
        )
        store.delete(stored_name)
        return ProcessDecision()

    try:
        data = store.open(stored_name).read_bytes()
        rows = parse_spreadsheet(data, original_name)
        categories = await products.ensure_category_names(
            tenant_id,
            _category_names_from_rows(rows),
        )
        units: dict[str, UUID] = {}
        for item in await products.list_units(tenant_id):
            units[item.name.casefold()] = item.id
            units[item.symbol.casefold()] = item.id
        commands = commands_for_rows(tenant_id, rows, categories, units)
        created_count, skipped_count = await products.add_many_from_import(commands)
        await jobs.complete(job_id, created_count)
    except Exception as exc:
        action, delay, message = next_attempt(attempts, exc)
        if action == "fail":
            await jobs.fail(job_id, message)
            store.delete(stored_name)
            await events.publish(tenant_id, _event(job_id, "failed", 0, message, 0))
            return ProcessDecision()
        await jobs.record_attempt(job_id, attempts + 1)
        return ProcessDecision(retry_ms=delay)

    store.delete(stored_name)
    await events.publish(
        tenant_id,
        _event(job_id, "completed", created_count, None, skipped_count),
    )
    return ProcessDecision()
