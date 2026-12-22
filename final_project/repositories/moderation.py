from collections.abc import Awaitable, Callable

import asyncpg

from clients.postgres import PostgresModerationStorage
from clients.redis import PredictionCache
from models import ModerationResult


class ItemNotFoundError(Exception):
    pass


class ItemClosedError(ItemNotFoundError):
    pass


class ModerationRepository:
    def __init__(self, storage: PostgresModerationStorage, cache: PredictionCache):
        self.storage = storage
        self.cache = cache

    async def get_prediction(
        self,
        item_id: int,
        predict: Callable[[bool, int], Awaitable[bool]],
    ) -> bool:
        cached = await self.cache.get_prediction(item_id)
        if cached is not None:
            return cached

        item = await self.storage.get_prediction_data(item_id)
        if item is None:
            raise ItemNotFoundError(f"Item {item_id} not found")
        if item["is_closed"]:
            raise ItemClosedError(f"Item {item_id} is closed")

        approved = await predict(item["is_verified"], item["images_qty"])

        # Во время предсказания соединение свободно. Если /close успел
        # завершиться, результат не должен снова появиться в Redis.
        async with self.storage.transaction() as conn:
            if not await self.storage.is_open(conn, item_id):
                raise ItemClosedError(f"Item {item_id} is closed")
            await self.cache.set_prediction(item_id, approved)
        return approved

    async def get_result(self, task_id: int) -> ModerationResult | None:
        cached = await self.cache.get_result(task_id)
        if cached is not None:
            return cached

        # Сохраняем результат до снятия блокировки строки, чтобы параллельное
        # изменение статуса не сбросило кэш раньше нашей записи.
        async with self.storage.transaction() as conn:
            result = await self.storage.get_result(conn, task_id)
            if result is not None:
                await self.cache.set_result(result)
            return result

    async def complete_task(
        self,
        connection: asyncpg.Connection,
        task_id: int,
        item_id: int,
        is_violation: bool,
    ) -> bool:
        updated = await self.storage.complete_task(
            connection, task_id, item_id, is_violation
        )
        if updated:
            await self.cache.delete_result(task_id)
        return updated

    async def fail_task(
        self, connection: asyncpg.Connection, task_id: int, item_id: int, error: str
    ) -> bool:
        updated = await self.storage.fail_task(connection, task_id, item_id, error)
        if updated:
            await self.cache.delete_result(task_id)
        return updated

    async def close_item(self, item_id: int) -> None:
        async with self.storage.transaction() as conn:
            task_ids = await self.storage.close_item(conn, item_id)
            if task_ids is None:
                raise ItemNotFoundError(f"Item {item_id} not found")
            await self.cache.delete_item(item_id, task_ids)
