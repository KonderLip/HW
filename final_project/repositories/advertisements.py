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
        INSERT INTO advertisements (seller_id, name, description, category, images_qty)
        VALUES ($1, $2, $3, $4, $5)
        RETURNING id
        """,
        seller_id,
        name,
        description,
        category,
        images_qty,
    )
