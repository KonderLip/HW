import asyncio
import fcntl
import json
from datetime import UTC, datetime

import asyncpg

import settings
from database import DATABASE_URL


async def collect_metrics(connection: asyncpg.Connection) -> dict:
    row = await connection.fetchrow("""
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
    return {**row, "alert": (row["oldest_pending_seconds"] or 0) > 600}


async def check() -> dict:
    try:
        connection = await asyncpg.connect(DATABASE_URL, timeout=5, command_timeout=10)
        try:
            return {"ok": True, **await collect_metrics(connection)}
        finally:
            await connection.close()
    except (OSError, asyncpg.PostgresError, asyncpg.InterfaceError) as exc:
        return {"ok": False, "error": str(exc) or type(exc).__name__}


def main():
    settings.LOGS_DIR.mkdir(exist_ok=True)
    with (settings.LOGS_DIR / "moderation_monitor.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return

        record = {"timestamp": datetime.now(UTC).isoformat(), **asyncio.run(check())}
        path = settings.LOGS_DIR / "moderation_monitor.log"
        with path.open("a", encoding="utf-8") as log:
            log.write(json.dumps(record, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
