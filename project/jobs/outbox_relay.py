import asyncio
import logging

import asyncpg
from aiokafka import AIOKafkaProducer
from aiokafka.errors import KafkaError

from database import create_pool
from jobs.kafka import kafka_producer
from repositories import outbox

logger = logging.getLogger(__name__)


async def publish_batch(
    pool: asyncpg.Pool, producer: AIOKafkaProducer, limit: int = 100
) -> int:
    async with pool.acquire() as connection, connection.transaction():
        rows = await outbox.get_unpublished(connection, limit)
        for row in rows:
            # asyncpg возвращает JSONB строкой, сериализовать повторно не нужно.
            await producer.send_and_wait(
                row["topic"], key=row["key"].encode(), value=row["payload"].encode()
            )

        if rows:
            await outbox.mark_published(connection, [row["id"] for row in rows])
        return len(rows)


async def main():
    async with create_pool() as pool:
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
    logging.basicConfig(level=logging.INFO)
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
