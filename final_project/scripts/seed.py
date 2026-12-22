"""Набор тестовых объявлений для k6. Повторный запуск дополняет его до 1000."""

import asyncio
import json
from pathlib import Path

import asyncpg

from settings import DATABASE_URL

COUNT = 1000
OUTPUT = Path(__file__).resolve().parents[1] / "load" / "items.json"


async def seed(connection: asyncpg.Connection) -> list[int]:
    async with connection.transaction():
        seller_id = await connection.fetchval(
            "SELECT id FROM users WHERE first_name = 'k6' AND last_name = 'moderation-load' ORDER BY id LIMIT 1"
        )
        if seller_id is None:
            seller_id = await connection.fetchval(
                "INSERT INTO users (first_name, last_name) VALUES ('k6', 'moderation-load') RETURNING id"
            )
        rows = await connection.fetch(
            """
            SELECT id FROM advertisements
            WHERE seller_id = $1 AND NOT is_closed AND name LIKE 'k6-%'
            ORDER BY id LIMIT $2
            """,
            seller_id,
            COUNT,
        )
        ids = [row["id"] for row in rows]
        if len(ids) < COUNT:
            new_rows = await connection.fetch(
                """
                INSERT INTO advertisements (seller_id, name, description, category, images_qty)
                SELECT $1, 'k6-' || i, 'Load test', 1, i % 4
                FROM generate_series(1, $2::int) AS i
                RETURNING id
                """,
                seller_id,
                COUNT - len(ids),
            )
            ids.extend(row["id"] for row in new_rows)
        return sorted(ids)


async def main():
    connection = await asyncpg.connect(DATABASE_URL)
    try:
        ids = await seed(connection)
    finally:
        await connection.close()
    OUTPUT.write_text(json.dumps(ids), encoding="utf-8")
    print(f"{len(ids)} items -> {OUTPUT}")


if __name__ == "__main__":
    asyncio.run(main())
