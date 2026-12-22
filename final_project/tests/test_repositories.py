import asyncpg
import pytest

from repositories.advertisements import create_item
from repositories.users import create_user


@pytest.mark.integration
async def test_create_user_and_item(connection, storage):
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
    item = await connection.fetchrow(
        "SELECT * FROM advertisements WHERE id = $1", item_id
    )
    assert dict(item) == {
        "id": item_id,
        "seller_id": seller_id,
        "name": "Стол",
        "description": "Из дуба",
        "category": 3,
        "images_qty": 5,
        "is_closed": False,
    }
    data = await storage.get_prediction_data(item_id)
    assert dict(data) == {"is_verified": True, "images_qty": 5, "is_closed": False}


@pytest.mark.integration
async def test_missing_seller(connection):
    with pytest.raises(asyncpg.ForeignKeyViolationError):
        await create_item(connection, 1, "Стол", "", 2, 0)


@pytest.mark.integration
async def test_task_status_is_final(storage, item_id, task_id):
    async with storage.transaction() as conn:
        pending = await storage.get_result(conn, task_id)
        assert pending.status == "pending"
        assert await storage.complete_task(conn, task_id, item_id, False)
        assert not await storage.fail_task(conn, task_id, item_id, "timeout")
        assert not await storage.complete_task(conn, task_id, item_id, True)

    async with storage.transaction() as conn:
        result = await storage.get_result(conn, task_id)
        assert result.status == "completed"
        assert result.is_violation is False
        assert result.error_message is None


@pytest.mark.integration
async def test_close_returns_deleted_task_ids(storage, item_id, task_id):
    async with storage.transaction() as conn:
        assert await storage.close_item(conn, item_id) == [task_id]
        assert await storage.get_result(conn, task_id) is None
        assert await storage.close_item(conn, item_id) == []
        assert await storage.close_item(conn, item_id + 1) is None
