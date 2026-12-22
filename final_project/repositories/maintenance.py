import asyncpg

LOCK_ID = 5_000_001


async def queue_stats(connection: asyncpg.Connection) -> asyncpg.Record:
    return await connection.fetchrow("""
        SELECT
            (SELECT count(*) FROM moderation_results
             WHERE status = 'pending') AS pending_count,
            (SELECT extract(epoch FROM now() - min(created_at))::float8
             FROM moderation_results WHERE status = 'pending') AS oldest_pending_seconds,
            (SELECT count(*) FROM outbox
             WHERE published_at IS NULL) AS unpublished_count,
            (SELECT extract(epoch FROM now() - min(created_at))::float8
             FROM outbox WHERE published_at IS NULL) AS oldest_unpublished_seconds,
            (SELECT count(*) FROM moderation_results
             WHERE status = 'failed' AND processed_at >= now() - interval '1 hour')
             AS failed_last_hour
        """)


async def prune(connection: asyncpg.Connection) -> tuple[str, str] | None:
    acquired = await connection.fetchval("SELECT pg_try_advisory_lock($1)", LOCK_ID)
    if not acquired:
        return None

    try:
        async with connection.transaction():
            outbox = await connection.execute("""
                DELETE FROM outbox
                WHERE published_at IS NOT NULL
                  AND published_at < now() - interval '24 hours'
                """)
            events = await connection.execute("""
                DELETE FROM processed_events
                WHERE processed_at < now() - interval '7 days'
                """)
        return outbox, events
    finally:
        await connection.fetchval("SELECT pg_advisory_unlock($1)", LOCK_ID)
