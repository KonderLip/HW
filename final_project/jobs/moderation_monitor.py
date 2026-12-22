import asyncio
import fcntl
import json
from datetime import UTC, datetime
from uuid import uuid4

import asyncpg

import settings
from repositories.maintenance import queue_stats
from settings import DATABASE_URL


async def collect_metrics(connection: asyncpg.Connection) -> dict:
    row = await queue_stats(connection)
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

        record = {
            "timestamp": datetime.now(UTC).isoformat(),
            "trace_id": uuid4().hex,
            **asyncio.run(check()),
        }
        path = settings.LOGS_DIR / "moderation_monitor.log"
        with path.open("a", encoding="utf-8") as log:
            log.write(json.dumps(record, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
