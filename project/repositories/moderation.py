from collections.abc import Awaitable, Callable
from contextlib import nullcontext

import asyncpg

from cache import PredictionCache
from repositories.items import get_prediction_data
from schemas import ModerationResult
from settings import REQUESTS_TOPIC


class ItemNotFoundError(Exception):
    pass


class ItemClosedError(ItemNotFoundError):
    pass


class ModerationRepository:
    def __init__(self, pool: asyncpg.Pool, cache: PredictionCache):
        self.pool = pool
        self.cache = cache

    async def get_prediction(
        self,
        item_id: int,
        predict: Callable[[bool, int], Awaitable[bool]],
        connection: asyncpg.Connection | None = None,
    ) -> bool:
        cached = await self.cache.get_prediction(item_id)
        if cached is not None:
            return cached

        # Воркер передаёт соединение своей транзакции. При попадании в кэш
        # HTTP-запрос вообще не занимает соединение из пула.
        source = self.pool.acquire() if connection is None else nullcontext(connection)
        async with source as conn, conn.transaction():
            item = await get_prediction_data(conn, item_id)
            if item is None:
                raise ItemNotFoundError(f"Item {item_id} not found")
            if item["is_closed"]:
                raise ItemClosedError(f"Item {item_id} is closed")

            approved = await predict(item["is_verified"], item["images_qty"])
            await self.cache.set_prediction(item_id, approved)
            return approved

    async def get_result(self, task_id: int) -> ModerationResult | None:
        cached = await self.cache.get_result(task_id)
        if cached is not None:
            return cached

        # FOR SHARE удерживает строку до записи в кэш. Иначе параллельный
        # UPDATE или DELETE может инвалидировать ключ раньше этой записи.
        async with self.pool.acquire() as conn, conn.transaction():
            row = await conn.fetchrow(
                """
                SELECT id AS task_id, status, is_violation, error_message
                FROM moderation_results WHERE id = $1 FOR SHARE
                """,
                task_id,
            )
            if row is None:
                return None

            result = ModerationResult(**row)
            await self.cache.set_result(result)
            return result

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
        if updated is not None:
            await self.cache.delete_result(task_id)
        return updated is not None

    async def fail_task(
        self, connection: asyncpg.Connection, task_id: int, item_id: int, error: str
    ) -> None:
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
        if updated is not None:
            await self.cache.delete_result(task_id)

    async def close_item(self, item_id: int) -> None:
        async with self.pool.acquire() as conn, conn.transaction():
            found = await conn.fetchval(
                "UPDATE items SET is_closed = TRUE WHERE id = $1 RETURNING id",
                item_id,
            )
            if found is None:
                raise ItemNotFoundError(f"Item {item_id} not found")

            rows = await conn.fetch(
                "DELETE FROM moderation_results WHERE item_id = $1 RETURNING id",
                item_id,
            )
            await conn.execute(
                """
                DELETE FROM outbox
                WHERE topic = $1 AND key = $2 AND published_at IS NULL
                """,
                REQUESTS_TOPIC,
                str(item_id),
            )
            await self.cache.delete_item(item_id, [row["id"] for row in rows])
