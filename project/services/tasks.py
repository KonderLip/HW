import logging
from uuid import uuid4

import asyncpg

from observability.tracing import trace_id
from repositories import outbox, tasks
from repositories.moderation import ItemNotFoundError
from schemas import ModerationEvent

logger = logging.getLogger(__name__)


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
        await outbox.add_event(connection, event, trace_id.get() or event.event_id.hex)

    logger.info(
        "POST /async_predict task_id=%s event_id=%s pending",
        event.task_id,
        event.event_id,
    )
    return event.task_id
