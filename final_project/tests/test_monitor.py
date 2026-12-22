import json
from unittest.mock import AsyncMock

import pytest

fcntl = pytest.importorskip("fcntl")
from jobs import moderation_monitor as monitor


@pytest.mark.integration
async def test_empty_queues(connection):
    metrics = await monitor.collect_metrics(connection)
    assert metrics == {
        "pending_count": 0,
        "oldest_pending_seconds": None,
        "unpublished_count": 0,
        "oldest_unpublished_seconds": None,
        "failed_last_hour": 0,
        "alert": False,
    }


@pytest.mark.parametrize(("age", "alert"), [(599, False), (600, False), (601, True)])
@pytest.mark.integration
async def test_metrics(connection, task_id, item_id, age, alert):
    async with connection.transaction():
        await connection.execute(
            "UPDATE moderation_results SET created_at = now() - $1 * interval '1 second'",
            age,
        )
        await connection.execute(
            "UPDATE outbox SET created_at = now() - interval '30 seconds'"
        )
        await connection.execute(
            """
            INSERT INTO moderation_results (item_id, status, error_message, processed_at)
            VALUES ($1, 'failed', 'recent', now() - interval '20 minutes'),
                   ($1, 'failed', 'old', now() - interval '2 hours')
            """,
            item_id,
        )
        metrics = await monitor.collect_metrics(connection)
        assert metrics == {
            "pending_count": 1,
            "oldest_pending_seconds": age,
            "unpublished_count": 1,
            "oldest_unpublished_seconds": 30,
            "failed_last_hour": 1,
            "alert": alert,
        }


def test_db_unavailable(logs_dir, monkeypatch):
    monkeypatch.setattr(
        monitor.asyncpg, "connect", AsyncMock(side_effect=OSError("offline"))
    )
    monitor.main()
    path = logs_dir / "moderation_monitor.log"
    record = json.loads(path.read_text(encoding="utf-8"))
    assert record["ok"] is False
    assert record["error"] == "offline"


def test_skip_overlapping_run(logs_dir, monkeypatch):
    check = AsyncMock()
    monkeypatch.setattr(monitor, "check", check)
    with (logs_dir / "moderation_monitor.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        monitor.main()

    check.assert_not_awaited()
    assert not (logs_dir / "moderation_monitor.log").exists()
