import asyncpg


async def create_item(
    connection: asyncpg.Connection,
    seller_id: int,
    name: str,
    description: str,
    category: int,
    images_qty: int,
) -> int:
    return await connection.fetchval(
        """
        INSERT INTO items (seller_id, name, description, category, images_qty)
        VALUES ($1, $2, $3, $4, $5)
        RETURNING id
        """,
        seller_id,
        name,
        description,
        category,
        images_qty,
    )


async def get_prediction_data(
    connection: asyncpg.Connection, item_id: int
) -> asyncpg.Record | None:
    return await connection.fetchrow(
        """
        SELECT u.is_verified, i.images_qty, i.is_closed
        FROM items i
        JOIN users u ON u.id = i.seller_id
        WHERE i.id = $1
        FOR SHARE OF i
        """,
        item_id,
    )
