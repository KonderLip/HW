from uuid import UUID

import asyncpg
from pydantic import ValidationError

from clients.postgres import acquire
from models import ModerationEvent
from settings import REQUESTS_TOPIC


async def add_event(
    connection: asyncpg.Connection, event: ModerationEvent, trace_id: str
) -> None:
    await connection.execute(
        """
        INSERT INTO outbox (event_id, topic, key, payload, trace_id)
        VALUES ($1, $2, $3, $4::jsonb, $5)
        """,
        event.event_id,
        REQUESTS_TOPIC,
        str(event.item_id),
        event.model_dump_json(),
        trace_id,
    )


async def get_unpublished(connection: asyncpg.Connection, limit: int):
    return await connection.fetch(
        """
        SELECT id, topic, key, payload, trace_id, event_id FROM outbox
        WHERE published_at IS NULL
        ORDER BY id LIMIT $1
        FOR UPDATE SKIP LOCKED
        """,
        limit,
    )


async def mark_published(connection: asyncpg.Connection, ids: list[int]) -> None:
    await connection.execute(
        "UPDATE outbox SET published_at = now() WHERE id = ANY($1::bigint[])",
        ids,
    )


async def find_event(pool: asyncpg.Pool, data) -> ModerationEvent | None:
    if not isinstance(data, dict):
        return None
    async with acquire(pool) as conn:
        return await _find_event(conn, data)


async def _find_event(conn: asyncpg.Connection, data: dict) -> ModerationEvent | None:
    try:
        event_id = UUID(str(data.get("event_id")))
    except ValueError:
        task_id, item_id = data.get("task_id"), data.get("item_id")
        if type(task_id) is not int or type(item_id) is not int:
            return None
        payload = await conn.fetchval(
            """
            SELECT payload FROM outbox
            WHERE topic = $1 AND payload->>'task_id' = $2 AND key = $3
            """,
            REQUESTS_TOPIC,
            str(task_id),
            str(item_id),
        )
    else:
        payload = await conn.fetchval(
            "SELECT payload FROM outbox WHERE event_id = $1", event_id
        )

    if payload is None:
        return None
    try:
        return ModerationEvent.model_validate_json(payload)
    except ValidationError:
        return None


async def backlog(connection: asyncpg.Connection) -> asyncpg.Record:
    return await connection.fetchrow("""
        SELECT count(*) AS size,
               COALESCE(extract(epoch FROM now() - min(created_at)), 0)::float AS age
        FROM outbox WHERE published_at IS NULL
        """)
