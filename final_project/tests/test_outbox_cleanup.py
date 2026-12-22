import asyncio

import asyncpg
import pytest

from jobs.outbox_cleanup import cleanup
from repositories.maintenance import LOCK_ID


@pytest.fixture
async def old_rows(connection):
    await connection.execute("""
        INSERT INTO outbox (event_id, topic, key, payload, created_at, published_at)
        VALUES (gen_random_uuid(), 'moderation.requests', '1', '{}',
                now() - interval '3 days', now() - interval '25 hours');

        INSERT INTO processed_events (event_id, processed_at)
        VALUES (gen_random_uuid(), now() - interval '8 days');
        """)


@pytest.mark.integration
async def test_retention(connection, old_rows):
    # В одной транзакции now() фиксирован, включая точную границу срока.
    async with connection.transaction():
        await connection.execute("""
            INSERT INTO outbox (event_id, topic, key, payload, created_at, published_at)
            SELECT gen_random_uuid(), 'moderation.requests', key, '{}',
                   now() - interval '3 days', published_at
            FROM (VALUES
                ('2', NULL),
                ('3', now() - interval '24 hours'),
                ('4', now() - interval '1 hour')
            ) AS events(key, published_at);

            INSERT INTO processed_events (event_id, processed_at)
            VALUES (gen_random_uuid(), now() - interval '7 days'),
                   (gen_random_uuid(), now());
            """)
        await cleanup(connection)
        await cleanup(connection)

        keys = await connection.fetchval(
            "SELECT array_agg(key ORDER BY key) FROM outbox"
        )
        assert keys == ["2", "3", "4"]
        assert await connection.fetchval("SELECT count(*) FROM processed_events") == 2
        assert await connection.fetchval(
            "SELECT min(processed_at) = now() - interval '7 days' FROM processed_events"
        )


@pytest.mark.integration
async def test_busy_lock(pool, connection, old_rows):
    async with pool.acquire() as other, other.transaction():
        await other.execute("SELECT pg_advisory_xact_lock($1)", LOCK_ID)
        await asyncio.wait_for(cleanup(connection), timeout=1)
        assert await connection.fetchval("SELECT count(*) FROM outbox") == 1
        assert await connection.fetchval("SELECT count(*) FROM processed_events") == 1

    await cleanup(connection)
    assert await connection.fetchval("SELECT count(*) FROM outbox") == 0
    assert await connection.fetchval("SELECT count(*) FROM processed_events") == 0


@pytest.mark.integration
async def test_rollback_and_unlock(pool, connection, old_rows):
    await connection.execute("ALTER TABLE processed_events RENAME TO events_backup")
    with pytest.raises(asyncpg.UndefinedTableError):
        await cleanup(connection)

    assert await connection.fetchval("SELECT count(*) FROM outbox") == 1
    async with pool.acquire() as other, other.transaction():
        assert await other.fetchval("SELECT pg_try_advisory_xact_lock($1)", LOCK_ID)
