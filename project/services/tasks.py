from uuid import uuid4

import asyncpg

from repositories import outbox, tasks
from schemas import ModerationEvent
from services.moderation import ItemNotFoundError


async def enqueue(connection: asyncpg.Connection, item_id: int) -> int:
    async with connection.transaction():
        task = await tasks.create_task(connection, item_id)
        if task is None:
            raise ItemNotFoundError(f"Item {item_id} not found")

        event = ModerationEvent(
            event_id=uuid4(),
            task_id=task["id"],
            item_id=item_id,
            created_at=task["created_at"],
        )
        await outbox.add_event(connection, event)
        return task["id"]
