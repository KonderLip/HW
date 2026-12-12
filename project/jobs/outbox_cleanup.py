import asyncio
import logging

import asyncpg

from database import DATABASE_URL

logger = logging.getLogger(__name__)
LOCK_ID = 5_000_001


async def cleanup(connection: asyncpg.Connection) -> None:
    acquired = await connection.fetchval("SELECT pg_try_advisory_lock($1)", LOCK_ID)
    if not acquired:
        logger.info("Очистка уже выполняется")
        return

    try:
        async with connection.transaction():
            outbox = await connection.execute("""
                DELETE FROM outbox
                WHERE published_at IS NOT NULL
                  AND published_at < now() - interval '24 hours'
                """)
            events = await connection.execute("""
                DELETE FROM processed_events
                WHERE processed_at < now() - interval '7 days'
                """)
        logger.info("outbox: %s, processed_events: %s", outbox, events)
    finally:
        await connection.fetchval("SELECT pg_advisory_unlock($1)", LOCK_ID)


async def main():
    connection = await asyncpg.connect(DATABASE_URL, timeout=5)
    try:
        await cleanup(connection)
    finally:
        await connection.close()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(main())
