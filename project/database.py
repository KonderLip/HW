import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import asyncpg

import settings
from observability.metrics import PG_IN_USE, PG_SIZE, PG_TIMEOUTS, PG_WAIT, PG_WAITERS

DATABASE_URL = os.getenv(
    "DATABASE_URL", "postgresql://postgres:postgres@localhost:5435/hw"
)


class DatabaseUnavailable(OSError):
    pass


def create_pool() -> asyncpg.Pool:
    PG_SIZE.set(10)
    return asyncpg.create_pool(
        DATABASE_URL, min_size=0, max_size=10, timeout=5, command_timeout=10
    )


@asynccontextmanager
async def acquire(pool: asyncpg.Pool) -> AsyncIterator[asyncpg.Connection]:
    with PG_WAITERS.track_inprogress(), PG_WAIT.time():
        try:
            conn = await pool.acquire(timeout=settings.PG_POOL_ACQUIRE_TIMEOUT_S)
        except TimeoutError as exc:
            PG_TIMEOUTS.inc()
            raise DatabaseUnavailable("PostgreSQL pool timeout") from exc
        except (OSError, asyncpg.PostgresError, asyncpg.InterfaceError) as exc:
            raise DatabaseUnavailable("PostgreSQL unavailable") from exc

    try:
        with PG_IN_USE.track_inprogress():
            yield conn
    finally:
        await pool.release(conn)
