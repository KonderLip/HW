import asyncio
import json
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, call

import pytest
from aiokafka import TopicPartition
from aiokafka.errors import KafkaConnectionError
from redis.exceptions import RedisError

import settings
from services import moderation
from services.moderation import ModerationService
from workers import moderation as worker


@pytest.fixture
async def msg(connection, task_id):
    row = await connection.fetchrow("SELECT topic, key, payload FROM outbox")
    return SimpleNamespace(
        topic=row["topic"],
        key=row["key"].encode(),
        value=row["payload"].encode(),
        headers=[("trace_id", b"worker-test")],
        partition=2,
        offset=42,
    )


@pytest.fixture
def service(repository):
    service = ModerationService(repository)
    service.predict = AsyncMock(wraps=service.predict)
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


@pytest.mark.integration
async def test_duplicate(
    repository, process, service, consumer, producer, connection, task_id, sample
):
    completed = sample("moderation_messages_total", status="completed")
    duplicates = sample("moderation_messages_total", status="duplicate")
    observations = sample("moderation_task_e2e_seconds_count")
    assert (await repository.get_result(task_id)).status == "pending"
    await process()
    await process()

    assert sample("moderation_messages_total", status="completed") - completed == 1
    assert sample("moderation_messages_total", status="duplicate") - duplicates == 1
    assert sample("moderation_task_e2e_seconds_count") - observations == 1
    service.predict.assert_called_once()
    producer.send_and_wait.assert_not_awaited()
    assert await connection.fetchval("SELECT count(*) FROM processed_events") == 1
    task = await repository.get_result(task_id)
    assert task.status == "completed"
    assert task.is_violation is True
    assert (
        consumer.commit.await_args_list
        == [call({TopicPartition("moderation.requests", 2): 43})] * 2
    )


@pytest.mark.integration
async def test_concurrent_duplicate(process, service, connection):
    await asyncio.gather(process(), process())
    service.predict.assert_called_once()
    assert await connection.fetchval("SELECT count(*) FROM processed_events") == 1


@pytest.mark.integration
async def test_retry_after_commit_error(process, service, consumer):
    consumer.commit.side_effect = [KafkaConnectionError(), None]
    with pytest.raises(KafkaConnectionError):
        await process()

    await process()
    service.predict.assert_called_once()
    assert consumer.commit.await_count == 2


@pytest.mark.integration
async def test_temporary_then_success(
    repository, process, service, sleep, producer, connection, task_id, sample
):
    before = sample("moderation_retries_total")
    service.predict.side_effect = [
        worker.TemporaryModerationError("busy"),
        TimeoutError("timeout"),
        True,
    ]
    await process()

    assert sample("moderation_retries_total") - before == 2
    assert service.predict.call_count == 3
    assert sleep.await_count == 2
    producer.send_and_wait.assert_not_awaited()
    task = await repository.get_result(task_id)
    assert task.status == "completed"
    assert task.is_violation is False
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
@pytest.mark.integration
async def test_dlq(
    repository,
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
    sample,
):
    dlq = sample("moderation_dlq_total")
    retries = sample("moderation_retries_total")
    failures = sample("moderation_messages_total", status="failed")
    assert (await repository.get_result(task_id)).status == "pending"
    service.predict.side_effect = errors
    await process()

    assert sample("moderation_retries_total") - retries == attempts - 1
    assert sample("moderation_dlq_total") - dlq == 1
    assert sample("moderation_messages_total", status="failed") - failures == 1
    assert service.predict.call_count == attempts
    assert sleep.await_count == attempts - 1
    producer.send_and_wait.assert_awaited_once()
    assert producer.send_and_wait.await_args.kwargs["headers"] == msg.headers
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

    task = await repository.get_result(task_id)
    assert task.status == "failed"
    assert task.is_violation is None
    assert task.error_message == payload["error"]
    consumer.commit.assert_awaited_once_with({TopicPartition(msg.topic, 2): 43})

    await process()
    producer.send_and_wait.assert_awaited_once()
    assert service.predict.call_count == attempts


@pytest.mark.integration
async def test_deleted_item(
    repository, process, connection, task_id, item_id, sleep, producer
):
    await connection.execute("DELETE FROM advertisements WHERE id = $1", item_id)
    await process()
    task = await repository.get_result(task_id)
    assert task.status == "failed"
    assert str(item_id) in task.error_message
    producer.send_and_wait.assert_awaited_once()
    sleep.assert_not_awaited()


@pytest.mark.integration
async def test_dlq_unavailable(
    repository, process, service, consumer, producer, connection, task_id
):
    service.predict.side_effect = worker.PermanentModerationError("bad item")
    producer.send_and_wait.side_effect = KafkaConnectionError()
    with pytest.raises(KafkaConnectionError):
        await process()

    consumer.commit.assert_not_awaited()
    assert await connection.fetchval("SELECT count(*) FROM processed_events") == 0
    assert (await repository.get_result(task_id)).status == "pending"


@pytest.mark.parametrize("value", [b"{", b"[]", b"\\xff", None])
@pytest.mark.integration
async def test_unreadable_message(process, msg, value, producer, consumer, service):
    msg.value = value
    await process()
    service.predict.assert_not_called()
    dlq = json.loads(producer.send_and_wait.await_args.kwargs["value"])
    assert dlq["error_type"] == "PermanentModerationError"
    assert dlq["attempts"] == 1
    consumer.commit.assert_awaited_once()


@pytest.mark.parametrize("field", ["created_at", "event_id", "item_id", "task_id"])
@pytest.mark.integration
async def test_invalid_event(
    repository, process, msg, field, service, connection, task_id, producer
):
    data = json.loads(msg.value)
    del data[field]
    msg.value = json.dumps(data).encode()
    await process()
    service.predict.assert_not_called()
    producer.send_and_wait.assert_awaited_once()
    assert (await repository.get_result(task_id)).status == "failed"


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


@pytest.mark.integration
async def test_closed_before_delivery(
    db_client, process, service, item_id, task_id, consumer, producer, connection
):
    assert (
        await db_client.post("/close", json={"item_id": item_id})
    ).status_code == 200
    await process()
    service.predict.assert_not_awaited()
    producer.send_and_wait.assert_not_awaited()
    consumer.commit.assert_awaited_once()
    assert await connection.fetchval("SELECT count(*) FROM moderation_results") == 0
    assert (await db_client.get(f"/moderation_result/{task_id}")).status_code == 404


@pytest.mark.integration
async def test_worker_reuses_prediction(db_client, process, service, item_id, task_id):
    response = await db_client.post("/simple_predict", json={"item_id": item_id})
    assert response.json() is False
    await process()
    service.predict.assert_not_awaited()
    task = (await db_client.get(f"/moderation_result/{task_id}")).json()
    assert task["status"] == "completed"
    assert task["is_violation"] is True


@pytest.mark.integration
async def test_worker_without_redis(
    process, cache, connection, consumer, task_id, monkeypatch
):
    with monkeypatch.context() as patch:
        patch.setattr(
            cache.redis, "delete", AsyncMock(side_effect=RedisError("offline"))
        )
        await process()
    query = "SELECT status FROM moderation_results WHERE id = $1"
    assert await connection.fetchval(query, task_id) == "completed"
    consumer.commit.assert_awaited_once()


@pytest.mark.integration
async def test_worker_releases_connection_during_model(
    process, service, pool, producer
):
    used = pool.get_size() - pool.get_idle_size()

    async def predict(verified, images):
        assert pool.get_size() - pool.get_idle_size() == used
        return True

    service.predict.side_effect = predict
    await process()
    service.predict.assert_awaited_once()
    producer.send_and_wait.assert_not_awaited()


@pytest.mark.integration
@pytest.mark.parametrize("result", ["timeout", "error"])
async def test_worker_retries_model_errors(
    process, producer, sample, monkeypatch, result
):
    if result == "timeout":
        monkeypatch.setattr(moderation, "model_delay", asyncio.Event().wait)
        monkeypatch.setattr(settings, "MODEL_TIMEOUT_S", 0.01)
    else:
        monkeypatch.setattr(settings, "MODEL_FAILURE_RATE", 1)
    monkeypatch.setattr(worker, "backoff_delay", lambda attempt: 0)
    failures = sample("model_predictions_total", result=result)
    retries = sample("moderation_retries_total")
    await process()
    assert sample("model_predictions_total", result=result) - failures == 3
    assert sample("moderation_retries_total") - retries == 2
    assert (
        json.loads(producer.send_and_wait.await_args.kwargs["value"])["attempts"] == 3
    )
