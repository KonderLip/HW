from uuid import UUID

import asyncpg


async def create_task(connection: asyncpg.Connection, item_id: int):
    return await connection.fetchrow(
        """
        INSERT INTO moderation_results (item_id)
        SELECT id FROM advertisements WHERE id = $1 AND NOT is_closed FOR SHARE
        RETURNING id, created_at
        """,
        item_id,
    )


async def register_event(connection: asyncpg.Connection, event_id: UUID) -> bool:
    inserted = await connection.fetchval(
        """
        INSERT INTO processed_events (event_id) VALUES ($1)
        ON CONFLICT DO NOTHING RETURNING event_id
        """,
        event_id,
    )
    return inserted is not None


async def was_processed(connection: asyncpg.Connection, event_id: UUID) -> bool:
    return await connection.fetchval(
        "SELECT EXISTS (SELECT 1 FROM processed_events WHERE event_id = $1)", event_id
    )
