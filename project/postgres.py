from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import asyncpg

from database import acquire
from schemas import ModerationResult
from settings import REQUESTS_TOPIC


class PostgresModerationStorage:
    def __init__(self, pool: asyncpg.Pool):
        self.pool = pool

    @asynccontextmanager
    async def transaction(self) -> AsyncIterator[asyncpg.Connection]:
        async with acquire(self.pool) as conn, conn.transaction():
            yield conn

    async def get_prediction_data(self, item_id: int) -> asyncpg.Record | None:
        async with acquire(self.pool) as conn:
            return await conn.fetchrow(
                """
                SELECT u.is_verified, i.images_qty, i.is_closed
                FROM items i
                JOIN users u ON u.id = i.seller_id
                WHERE i.id = $1
                """,
                item_id,
            )

    async def is_open(self, connection: asyncpg.Connection, item_id: int) -> bool:
        return await connection.fetchval(
            "SELECT NOT is_closed FROM items WHERE id = $1 FOR SHARE", item_id
        )

    async def get_result(
        self, connection: asyncpg.Connection, task_id: int
    ) -> ModerationResult | None:
        row = await connection.fetchrow(
            """
            SELECT id AS task_id, status, is_violation, error_message
            FROM moderation_results WHERE id = $1 FOR SHARE
            """,
            task_id,
        )
        return ModerationResult(**row) if row is not None else None

    async def complete_task(
        self,
        connection: asyncpg.Connection,
        task_id: int,
        item_id: int,
        is_violation: bool,
    ) -> bool:
        updated = await connection.fetchval(
            """
            UPDATE moderation_results
            SET status = 'completed', is_violation = $3, processed_at = now()
            WHERE id = $1 AND item_id = $2 AND status = 'pending'
            RETURNING id
            """,
            task_id,
            item_id,
            is_violation,
        )
        return updated is not None

    async def fail_task(
        self, connection: asyncpg.Connection, task_id: int, item_id: int, error: str
    ) -> bool:
        updated = await connection.fetchval(
            """
            UPDATE moderation_results
            SET status = 'failed', error_message = $3, processed_at = now()
            WHERE id = $1 AND (item_id = $2 OR item_id IS NULL) AND status = 'pending'
            RETURNING id
            """,
            task_id,
            item_id,
            error,
        )
        return updated is not None

    async def close_item(
        self, connection: asyncpg.Connection, item_id: int
    ) -> list[int] | None:
        found = await connection.fetchval(
            "UPDATE items SET is_closed = TRUE WHERE id = $1 RETURNING id",
            item_id,
        )
        if found is None:
            return None

        rows = await connection.fetch(
            "DELETE FROM moderation_results WHERE item_id = $1 RETURNING id",
            item_id,
        )
        await connection.execute(
            """
            DELETE FROM outbox
            WHERE topic = $1 AND key = $2 AND published_at IS NULL
            """,
            REQUESTS_TOPIC,
            str(item_id),
        )
        return [row["id"] for row in rows]
