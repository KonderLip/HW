import asyncio
import logging

import asyncpg
from aiokafka import AIOKafkaProducer
from aiokafka.errors import KafkaError
from prometheus_client import start_http_server

from clients.kafka import kafka_producer
from clients.postgres import acquire, create_pool
from observability.metrics import OUTBOX_AGE, OUTBOX_SIZE
from observability.tracing import bind_trace, configure_logging
from repositories import outbox
from settings import RELAY_METRICS_PORT

logger = logging.getLogger(__name__)


async def publish_batch(
    pool: asyncpg.Pool, producer: AIOKafkaProducer, limit: int = 100
) -> int:
    async with acquire(pool) as connection, connection.transaction():
        rows = await outbox.get_unpublished(connection, limit)
        for row in rows:
            with bind_trace(row["trace_id"]) as current:
                try:
                    await producer.send_and_wait(
                        row["topic"],
                        key=row["key"].encode(),
                        value=row["payload"].encode(),
                        headers=[("trace_id", current.encode())],
                    )
                except (KafkaError, OSError):
                    logger.exception(
                        "Не удалось отправить event_id=%s", row["event_id"]
                    )
                    raise
                logger.info(
                    "Опубликовано в %s event_id=%s", row["topic"], row["event_id"]
                )

        if rows:
            await outbox.mark_published(connection, [row["id"] for row in rows])
        return len(rows)


async def update_metrics(pool: asyncpg.Pool) -> None:
    async with acquire(pool) as connection:
        row = await outbox.backlog(connection)
    OUTBOX_SIZE.set(row["size"])
    OUTBOX_AGE.set(max(0, row["age"]))


async def monitor(pool: asyncpg.Pool) -> None:
    # Метрики обновляются и пока producer переподключается к Kafka.
    while True:
        try:
            await update_metrics(pool)
        except (OSError, asyncpg.PostgresError, asyncpg.InterfaceError) as exc:
            logger.warning("Ошибка чтения outbox: %s", exc)
            OUTBOX_SIZE.set(float("nan"))
            OUTBOX_AGE.set(float("nan"))
        await asyncio.sleep(2)


async def main():
    async with create_pool() as pool, asyncio.TaskGroup() as group:
        group.create_task(monitor(pool))
        while True:
            try:
                async with kafka_producer() as producer:
                    while True:
                        if not await publish_batch(pool, producer):
                            await asyncio.sleep(1)
            except (
                KafkaError,
                asyncpg.PostgresError,
                asyncpg.InterfaceError,
                OSError,
            ) as exc:
                logger.warning("Ошибка relay: %s. Повтор через 5 секунд", exc)
                await asyncio.sleep(5)


if __name__ == "__main__":
    configure_logging("relay")
    start_http_server(RELAY_METRICS_PORT)
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
