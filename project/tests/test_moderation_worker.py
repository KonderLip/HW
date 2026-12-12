import asyncio
import json
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, call

import pytest
from aiokafka import TopicPartition
from aiokafka.errors import KafkaConnectionError

from dependencies import get_moderation_service
from jobs import moderation_worker as worker
from repositories import tasks


@pytest.fixture
async def msg(connection, task_id):
    row = await connection.fetchrow("SELECT topic, key, payload FROM outbox")
    return SimpleNamespace(
        topic=row["topic"],
        key=row["key"].encode(),
        value=row["payload"].encode(),
        partition=2,
        offset=42,
    )


@pytest.fixture
def service():
    service = get_moderation_service()
    service.predict = Mock(wraps=service.predict)
    return service


@pytest.fixture
def consumer():
    return AsyncMock()


@pytest.fixture
def sleep(monkeypatch):
    sleep = AsyncMock()
    monkeypatch.setattr(worker.asyncio, "sleep", sleep)
    return sleep


@pytest.fixture
def process(pool, service, consumer, producer, msg):
    async def run():
        await worker.process_message(pool, service, consumer, producer, msg)

    return run


async def test_duplicate(process, service, consumer, producer, connection, task_id):
    await process()
    await process()

    service.predict.assert_called_once()
    producer.send_and_wait.assert_not_awaited()
    assert await connection.fetchval("SELECT count(*) FROM processed_events") == 1
    task = await tasks.get_result(connection, task_id)
    assert task["status"] == "completed"
    assert task["is_violation"] is True
    assert (
        consumer.commit.await_args_list
        == [call({TopicPartition("moderation.requests", 2): 43})] * 2
    )


async def test_concurrent_duplicate(process, service, connection):
    await asyncio.gather(process(), process())
    service.predict.assert_called_once()
    assert await connection.fetchval("SELECT count(*) FROM processed_events") == 1


async def test_retry_after_commit_error(process, service, consumer):
    consumer.commit.side_effect = [KafkaConnectionError(), None]
    with pytest.raises(KafkaConnectionError):
        await process()

    await process()
    service.predict.assert_called_once()
    assert consumer.commit.await_count == 2


async def test_temporary_then_success(
    process, service, sleep, producer, connection, task_id
):
    service.predict.side_effect = [
        worker.TemporaryModerationError("busy"),
        TimeoutError("timeout"),
        True,
    ]
    await process()

    assert service.predict.call_count == 3
    assert sleep.await_count == 2
    producer.send_and_wait.assert_not_awaited()
    task = await tasks.get_result(connection, task_id)
    assert task["status"] == "completed"
    assert task["is_violation"] is False
    assert await connection.fetchval("SELECT count(*) FROM processed_events") == 1


@pytest.mark.parametrize(
    ("errors", "attempts"),
    [
        ([worker.PermanentModerationError("bad item")], 1),
        ([ValueError("invalid model input")], 1),
        ([worker.TemporaryModerationError("busy")] * 3, 3),
        (
            [
                worker.TemporaryModerationError("busy"),
                worker.PermanentModerationError("gone"),
            ],
            2,
        ),
    ],
)
async def test_dlq(
    process,
    service,
    sleep,
    consumer,
    producer,
    msg,
    connection,
    task_id,
    errors,
    attempts,
):
    service.predict.side_effect = errors
    await process()

    assert service.predict.call_count == attempts
    assert sleep.await_count == attempts - 1
    producer.send_and_wait.assert_awaited_once()
    args, kwargs = producer.send_and_wait.await_args
    assert args == ("moderation.requests.dlq",)
    assert kwargs["key"] == msg.key
    payload = json.loads(kwargs["value"])
    assert payload["original"] == json.loads(msg.value)
    assert payload["source"] == {"topic": msg.topic, "partition": 2, "offset": 42}
    assert payload["error_type"] == type(errors[-1]).__name__
    assert payload["error"] == str(errors[-1])
    assert payload["attempts"] == attempts
    assert datetime.fromisoformat(payload["failed_at"]).tzinfo is not None

    task = await tasks.get_result(connection, task_id)
    assert task["status"] == "failed"
    assert task["is_violation"] is None
    assert task["error_message"] == payload["error"]
    consumer.commit.assert_awaited_once_with({TopicPartition(msg.topic, 2): 43})

    await process()
    producer.send_and_wait.assert_awaited_once()
    assert service.predict.call_count == attempts


async def test_deleted_item(process, connection, task_id, item_id, sleep, producer):
    await connection.execute("DELETE FROM items WHERE id = $1", item_id)
    await process()
    task = await tasks.get_result(connection, task_id)
    assert task["status"] == "failed"
    assert str(item_id) in task["error_message"]
    producer.send_and_wait.assert_awaited_once()
    sleep.assert_not_awaited()


async def test_dlq_unavailable(
    process, service, consumer, producer, connection, task_id
):
    service.predict.side_effect = worker.PermanentModerationError("bad item")
    producer.send_and_wait.side_effect = KafkaConnectionError()
    with pytest.raises(KafkaConnectionError):
        await process()

    consumer.commit.assert_not_awaited()
    assert await connection.fetchval("SELECT count(*) FROM processed_events") == 0
    assert (await tasks.get_result(connection, task_id))["status"] == "pending"


@pytest.mark.parametrize("value", [b"{", b"[]", b"\\xff", None])
async def test_unreadable_message(process, msg, value, producer, consumer, service):
    msg.value = value
    await process()
    service.predict.assert_not_called()
    dlq = json.loads(producer.send_and_wait.await_args.kwargs["value"])
    assert dlq["error_type"] == "PermanentModerationError"
    assert dlq["attempts"] == 1
    consumer.commit.assert_awaited_once()


@pytest.mark.parametrize("field", ["created_at", "event_id", "item_id", "task_id"])
async def test_invalid_event(
    process, msg, field, service, connection, task_id, producer
):
    data = json.loads(msg.value)
    del data[field]
    msg.value = json.dumps(data).encode()
    await process()
    service.predict.assert_not_called()
    producer.send_and_wait.assert_awaited_once()
    assert (await tasks.get_result(connection, task_id))["status"] == "failed"


@pytest.mark.parametrize("attempt", [0, 1, 2, 3, 4, 5, 6, 10])
@pytest.mark.parametrize("jitter", [0, worker.JITTER / 2, worker.JITTER])
def test_backoff_delay(attempt, jitter, monkeypatch):
    uniform = Mock(return_value=jitter)
    monkeypatch.setattr(worker.random, "uniform", uniform)
    delay = worker.backoff_delay(attempt)
    expected = min(0.5 * 2**attempt, 10)
    uniform.assert_called_once_with(0, worker.JITTER)
    assert delay == pytest.approx(expected + jitter)
    assert expected <= delay <= worker.MAX_DELAY + worker.JITTER
