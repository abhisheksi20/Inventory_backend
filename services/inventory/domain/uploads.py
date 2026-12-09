from __future__ import annotations

from services.inventory.domain.errors import DomainError

MAX_ATTEMPTS = 5
_RETRY_DELAYS_MS = (5_000, 30_000, 120_000, 120_000)


def retry_delay_ms(attempts: int) -> int | None:
    if attempts >= MAX_ATTEMPTS:
        return None
    return _RETRY_DELAYS_MS[attempts - 1]


def next_attempt(attempts: int, exc: Exception) -> tuple[str, int | None, str]:
    if isinstance(exc, DomainError):
        return ("fail", None, exc.message)
    updated = attempts + 1
    delay = retry_delay_ms(updated)
    if delay is None:
        return ("fail", None, "image processing failed")
    return ("retry", delay, "")
