import asyncpg
import pytest

from repositories.items import create_item, get_prediction_data
from repositories.users import create_user


@pytest.mark.integration
async def test_create_user_and_item(connection):
    seller_id = await create_user(connection, "Иван", "Петров", True, 2)
    user = await connection.fetchrow("SELECT * FROM users WHERE id = $1", seller_id)
    assert dict(user) == {
        "id": seller_id,
        "first_name": "Иван",
        "last_name": "Петров",
        "is_verified": True,
        "violations_qty": 2,
    }

    item_id = await create_item(connection, seller_id, "Стол", "Из дуба", 3, 5)
    item = await connection.fetchrow("SELECT * FROM items WHERE id = $1", item_id)
    assert dict(item) == {
        "id": item_id,
        "seller_id": seller_id,
        "name": "Стол",
        "description": "Из дуба",
        "category": 3,
        "images_qty": 5,
        "is_closed": False,
    }
    data = await get_prediction_data(connection, item_id)
    assert dict(data) == {"is_verified": True, "images_qty": 5, "is_closed": False}


@pytest.mark.integration
async def test_missing_seller(connection):
    with pytest.raises(asyncpg.ForeignKeyViolationError):
        await create_item(connection, 1, "Стол", "", 2, 0)
