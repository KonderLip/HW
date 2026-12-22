import asyncio
from unittest.mock import AsyncMock

import pytest
from redis.exceptions import RedisError

from clients import redis as storage
from models import ModerationResult


@pytest.mark.integration
@pytest.mark.parametrize("approved", [True, False])
async def test_prediction_cache(cache, approved):
    assert await cache.get_prediction(5) is None
    await cache.set_prediction(5, approved)
    assert await cache.get_prediction(5) is approved
    assert 0 < await cache.redis.ttl(f"{cache.prefix}:item:5") <= 300

    await cache.delete_item(5, [])
    assert await cache.get_prediction(5) is None


@pytest.mark.integration
@pytest.mark.parametrize(
    ("status", "violation", "error", "ttl"),
    [
        ("pending", None, None, 2),
        ("completed", False, None, 600),
        ("failed", None, "Ошибка модели", 600),
    ],
)
async def test_task_cache(cache, status, violation, error, ttl):
    result = ModerationResult(
        task_id=1, status=status, is_violation=violation, error_message=error
    )
    assert await cache.get_result(1) is None
    await cache.set_result(result)
    assert await cache.get_result(1) == result
    assert 0 < await cache.redis.ttl(f"{cache.prefix}:task:1") <= ttl
    await cache.delete_result(1)
    assert await cache.get_result(1) is None


@pytest.mark.integration
async def test_expired_prediction_is_recomputed(db_client, item_id, monkeypatch):
    monkeypatch.setattr(storage, "PREDICTION_TTL", 1)
    delay = AsyncMock()
    monkeypatch.setattr("services.moderation.model_delay", delay)

    async def predict():
        response = await db_client.post("/simple_predict", json={"item_id": item_id})
        assert response.json() is False

    await predict()
    await predict()
    assert delay.await_count == 1
    await asyncio.sleep(1.05)
    await predict()
    assert delay.await_count == 2


@pytest.mark.integration
@pytest.mark.parametrize("success", [True, False])
async def test_update_drops_pending(
    db_client, repository, connection, item_id, task_id, success
):
    url = f"/moderation_result/{task_id}"
    assert (await db_client.get(url)).json()["status"] == "pending"
    assert (await repository.cache.get_result(task_id)).status == "pending"

    async with connection.transaction():
        if success:
            await repository.complete_task(connection, task_id, item_id, True)
        else:
            await repository.fail_task(connection, task_id, item_id, "timeout")

    assert await repository.cache.get_result(task_id) is None
    expected = "completed" if success else "failed"
    assert (await db_client.get(url)).json()["status"] == expected
    assert (await repository.cache.get_result(task_id)).status == expected


@pytest.mark.integration
async def test_warm_cache_without_db(
    db_client, repository, item_id, task_id, monkeypatch
):
    url = f"/moderation_result/{task_id}"
    body = {"item_id": item_id}
    assert (await db_client.post("/simple_predict", json=body)).json() is False
    original = (await db_client.get(url)).json()
    monkeypatch.setattr(repository, "storage", None)
    assert (await db_client.post("/simple_predict", json=body)).json() is False
    assert (await db_client.get(url)).json() == original


@pytest.mark.integration
async def test_redis_failure_falls_back_to_db(
    db_client, cache, item_id, task_id, monkeypatch
):
    monkeypatch.setattr(
        cache.redis, "get", AsyncMock(side_effect=RedisError("offline"))
    )
    monkeypatch.setattr(
        cache.redis, "set", AsyncMock(side_effect=RedisError("offline"))
    )
    assert (
        await db_client.post("/simple_predict", json={"item_id": item_id})
    ).json() is False
    assert (await db_client.get(f"/moderation_result/{task_id}")).json()[
        "status"
    ] == "pending"
