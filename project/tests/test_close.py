import asyncio
from unittest.mock import AsyncMock

import pytest
from redis.exceptions import ConnectionError

from repositories.moderation import ItemClosedError
from services.tasks import enqueue


@pytest.mark.integration
async def test_close(db_client, cache, repository, connection, item_id, make_item):
    other = await make_item(verified=True)
    other_task = await enqueue(connection, other)
    pending = await enqueue(connection, item_id)
    completed = await enqueue(connection, item_id)
    failed = await enqueue(connection, item_id)
    await repository.complete_task(connection, completed, item_id, True)
    await repository.fail_task(connection, failed, item_id, "timeout")
    await connection.execute(
        "UPDATE outbox SET published_at = now() WHERE payload->>'task_id' = $1",
        str(completed),
    )

    body = {"item_id": item_id}
    await db_client.post("/simple_predict", json=body)
    await db_client.post("/simple_predict", json={"item_id": other})
    for task in (pending, completed, failed, other_task):
        assert (await db_client.get(f"/moderation_result/{task}")).status_code == 200
        assert await cache.get_result(task) is not None
    assert await cache.get_prediction(item_id) is False

    response = await db_client.post("/close", json=body)
    assert response.status_code == 200
    assert response.json() == {"item_id": item_id, "is_closed": True}
    assert await connection.fetchval(
        "SELECT is_closed FROM items WHERE id = $1", item_id
    )
    assert (
        await connection.fetchval(
            "SELECT count(*) FROM moderation_results WHERE item_id = $1", item_id
        )
        == 0
    )
    assert (
        await connection.fetchval(
            "SELECT count(*) FROM outbox WHERE key = $1 AND published_at IS NULL",
            str(item_id),
        )
        == 0
    )
    assert await connection.fetchval("SELECT count(published_at) FROM outbox") == 1

    assert await cache.get_prediction(item_id) is None
    for task in (pending, completed, failed):
        assert await cache.get_result(task) is None
        assert (await db_client.get(f"/moderation_result/{task}")).status_code == 404

    for url in ("/simple_predict", "/async_predict"):
        assert (await db_client.post(url, json=body)).status_code == 404
    assert (await db_client.post("/close", json=body)).status_code == 200
    assert await cache.get_prediction(other) is True
    assert await cache.get_result(other_task) is not None
    assert await connection.fetchval("SELECT item_id FROM moderation_results") == other


@pytest.mark.integration
async def test_close_without_tasks(db_client, item_id):
    response = await db_client.post("/close", json={"item_id": item_id})
    assert response.status_code == 200


@pytest.mark.integration
async def test_close_unknown_item(db_client):
    assert (await db_client.post("/close", json={"item_id": 1})).status_code == 404


@pytest.mark.integration
async def test_close_validation(db_client, invalid_body):
    response = await db_client.post("/close", json=invalid_body)
    assert response.status_code == 400


@pytest.mark.integration
async def test_close_with_redis_down(
    db_client, item_id, task_id, cache, connection, monkeypatch, sample
):
    await cache.set_prediction(item_id, True)
    await db_client.get(f"/moderation_result/{task_id}")
    before = sample("cache_requests_total", result="error")
    with monkeypatch.context() as patch:
        patch.setattr(cache.redis, "delete", AsyncMock(side_effect=ConnectionError()))
        response = await db_client.post("/close", json={"item_id": item_id})
    assert response.status_code == 200
    assert sample("cache_requests_total", result="error") - before == 1
    assert await connection.fetchval(
        "SELECT is_closed FROM items WHERE id = $1", item_id
    )
    assert await cache.get_prediction(item_id) is None
    assert await cache.get_result(task_id) is None


@pytest.mark.integration
async def test_close_during_prediction(repository, item_id, cache, pool):
    started = asyncio.Event()
    release = asyncio.Event()

    async def slow_predict(verified, images):
        started.set()
        await release.wait()
        return False

    used = pool.get_size() - pool.get_idle_size()
    async with asyncio.timeout(5):
        task = asyncio.create_task(repository.get_prediction(item_id, slow_predict))
        await started.wait()
        try:
            assert pool.get_size() - pool.get_idle_size() == used
            await repository.close_item(item_id)
        finally:
            release.set()
        with pytest.raises(ItemClosedError):
            await task
    assert await cache.get_prediction(item_id) is None
