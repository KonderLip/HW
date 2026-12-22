import asyncio
import logging

import asyncpg

from observability.tracing import bind_trace, configure_logging
from repositories.maintenance import prune
from settings import DATABASE_URL

logger = logging.getLogger(__name__)


async def cleanup(connection: asyncpg.Connection) -> None:
    result = await prune(connection)
    if result is None:
        logger.info("Очистка уже выполняется")
    else:
        logger.info("outbox: %s, processed_events: %s", *result)


async def main():
    connection = await asyncpg.connect(DATABASE_URL, timeout=5)
    try:
        await cleanup(connection)
    finally:
        await connection.close()


if __name__ == "__main__":
    configure_logging("cleanup")
    with bind_trace(None):
        asyncio.run(main())
