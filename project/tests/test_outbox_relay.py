import json

import pytest
from aiokafka.errors import KafkaConnectionError

from jobs.outbox_relay import publish_batch, update_metrics
from repositories.outbox import get_unpublished
from services.tasks import enqueue


@pytest.mark.integration
async def test_publish_once(pool, connection, task_id, item_id, producer):
    assert await publish_batch(pool, producer) == 1
    published = await connection.fetchval("SELECT published_at FROM outbox")
    assert published is not None

    assert await publish_batch(pool, producer) == 0
    assert await connection.fetchval("SELECT published_at FROM outbox") == published
    producer.send_and_wait.assert_awaited_once()
    args, kwargs = producer.send_and_wait.await_args
    assert args == ("moderation.requests",)
    assert kwargs["key"] == str(item_id).encode()
    assert json.loads(kwargs["value"])["task_id"] == task_id


@pytest.mark.integration
async def test_failed_batch_can_be_republished(
    pool, connection, task_id, item_id, producer
):
    await enqueue(connection, item_id)
    producer.send_and_wait.side_effect = [None, KafkaConnectionError()]
    with pytest.raises(KafkaConnectionError):
        await publish_batch(pool, producer)

    assert await connection.fetchval("SELECT count(published_at) FROM outbox") == 0
    producer.send_and_wait.side_effect = None
    assert await publish_batch(pool, producer) == 2


@pytest.mark.integration
async def test_second_relay_skips_locked_row(
    pool, connection, task_id, item_id, producer
):
    other_task = await enqueue(connection, item_id)
    async with connection.transaction():
        locked = await get_unpublished(connection, limit=1)
        assert json.loads(locked[0]["payload"])["task_id"] == task_id
        assert await publish_batch(pool, producer) == 1
        assert (
            json.loads(producer.send_and_wait.await_args.kwargs["value"])["task_id"]
            == other_task
        )

    assert await publish_batch(pool, producer) == 1


@pytest.mark.integration
async def test_backlog(pool, task_id, producer, sample):
    await update_metrics(pool)
    size = sample("outbox_unpublished")
    age = sample("outbox_oldest_unpublished_age_seconds")
    await publish_batch(pool, producer)
    await update_metrics(pool)
    assert sample("outbox_unpublished") - size == -1
    assert sample("outbox_oldest_unpublished_age_seconds") - age < 0
