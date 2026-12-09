from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from uuid import UUID

import aio_pika
from aio_pika import DeliveryMode, ExchangeType, Message

from services.inventory.application.process_import import ProcessDecision

logger = logging.getLogger(__name__)

EXCHANGE = "inventory.imports"
PROCESS_KEY = "process"
RETRY_QUEUES = {
    5_000: "inventory.imports.retry.5s",
    30_000: "inventory.imports.retry.30s",
    120_000: "inventory.imports.retry.120s",
}


class RabbitUploadBroker:
    def __init__(self, url: str) -> None:
        self._url = url
        self._exchange: aio_pika.abc.AbstractExchange | None = None
        self._queue: aio_pika.abc.AbstractQueue | None = None

    async def connect(self) -> None:
        connection = await aio_pika.connect_robust(self._url)
        channel = await connection.channel()
        await channel.set_qos(prefetch_count=1)
        exchange = await channel.declare_exchange(EXCHANGE, ExchangeType.DIRECT, durable=True)
        queue = await channel.declare_queue("inventory.imports", durable=True)
        await queue.bind(exchange, routing_key=PROCESS_KEY)
        for delay_ms, name in RETRY_QUEUES.items():
            retry = await channel.declare_queue(
                name,
                durable=True,
                arguments={
                    "x-message-ttl": delay_ms,
                    "x-dead-letter-exchange": EXCHANGE,
                    "x-dead-letter-routing-key": PROCESS_KEY,
                },
            )
            await retry.bind(exchange, routing_key=name)
        publish_channel = await connection.channel()
        self._exchange = await publish_channel.declare_exchange(
            EXCHANGE,
            ExchangeType.DIRECT,
            durable=True,
        )
        self._queue = queue

    async def enqueue(self, job_id: UUID) -> None:
        await self._publish(PROCESS_KEY, job_id)

    async def retry(self, job_id: UUID, delay_ms: int) -> None:
        await self._publish(RETRY_QUEUES.get(delay_ms, RETRY_QUEUES[120_000]), job_id)

    async def consume(self, handler: Callable[[UUID], Awaitable[ProcessDecision]]) -> None:
        if self._queue is None:
            raise RuntimeError("upload queue is not connected")
        async with self._queue.iterator() as messages:
            async for message in messages:
                await self._handle(message, handler)

    async def _handle(
        self,
        message: aio_pika.abc.AbstractIncomingMessage,
        handler: Callable[[UUID], Awaitable[ProcessDecision]],
    ) -> None:
        async with message.process(requeue=False):
            job_id = UUID(message.body.decode())
            try:
                decision = await handler(job_id)
            except Exception:
                logger.exception(
                    "import job failed before a decision",
                    extra={"job_id": str(job_id)},
                )
                await self.retry(job_id, 5_000)
                return
            if decision.retry_ms is not None:
                await self.retry(job_id, decision.retry_ms)

    async def _publish(self, routing_key: str, job_id: UUID) -> None:
        if self._exchange is None:
            raise RuntimeError("upload queue is not connected")
        await self._exchange.publish(
            Message(str(job_id).encode(), delivery_mode=DeliveryMode.PERSISTENT),
            routing_key=routing_key,
        )
