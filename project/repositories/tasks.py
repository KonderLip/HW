from uuid import UUID

import asyncpg


async def create_task(connection: asyncpg.Connection, item_id: int):
    return await connection.fetchrow(
        """
        INSERT INTO moderation_results (item_id)
        SELECT id FROM items WHERE id = $1 FOR KEY SHARE
        RETURNING id, created_at
        """,
        item_id,
    )


async def get_result(connection: asyncpg.Connection, task_id: int):
    return await connection.fetchrow(
        """
        SELECT id AS task_id, status, is_violation, error_message
        FROM moderation_results WHERE id = $1
        """,
        task_id,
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


async def complete_task(
    connection: asyncpg.Connection, task_id: int, item_id: int, is_violation: bool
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
    connection: asyncpg.Connection, task_id: int, item_id: int, error: str
) -> None:
    await connection.execute(
        """
        UPDATE moderation_results
        SET status = 'failed', error_message = $3, processed_at = now()
        WHERE id = $1 AND (item_id = $2 OR item_id IS NULL) AND status = 'pending'
        """,
        task_id,
        item_id,
        error,
    )
