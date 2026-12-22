import json
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest
from aiokafka import TopicPartition
from aiokafka.errors import KafkaConnectionError

from models import ModerationEvent
from observability.tracing import trace_id
from settings import DLQ_TOPIC, REQUESTS_TOPIC
from workers import moderation as worker


@pytest.fixture
def event():
    return ModerationEvent(
        event_id=uuid4(), task_id=5, item_id=7, created_at=datetime.now(UTC)
    )


@pytest.fixture
def message():
    return SimpleNamespace(
        topic=REQUESTS_TOPIC,
        key=b"7",
        value=b"invalid json",
        headers=[("trace_id", b"unit-trace")],
        partition=1,
        offset=18,
    )


@pytest.mark.parametrize(
    "failures, attempts, error",
    [
        (["temporary", "temporary", None], 3, None),
        (["permanent"], 1, worker.PermanentModerationError),
        (["temporary"] * 3, 3, worker.TemporaryModerationError),
        (["temporary", "permanent"], 2, worker.PermanentModerationError),
    ],
)
async def test_retry_policy(failures, attempts, error, monkeypatch, event, sample):
    errors = {
        "temporary": worker.TemporaryModerationError("timeout"),
        "permanent": worker.PermanentModerationError("missing"),
        None: None,
    }
    handle = AsyncMock(side_effect=[errors[f] for f in failures])
    sleep = AsyncMock()
    monkeypatch.setattr(worker, "handle_event", handle)
    monkeypatch.setattr(worker, "backoff_delay", lambda attempt: 2**attempt)
    monkeypatch.setattr(worker.asyncio, "sleep", sleep)
    before = sample("moderation_retries_total")
    result = await worker.handle_with_retry(Mock(), event, Mock())
    assert handle.await_count == attempts
    assert [c.args[0] for c in sleep.await_args_list] == [1, 2][: attempts - 1]
    assert sample("moderation_retries_total") - before == attempts - 1
    if error:
        assert isinstance(result[0], error)
        assert result[1] == attempts
    else:
        assert result is None


@pytest.mark.parametrize("offline", [False, True])
async def test_dlq_before_commit(message, producer, offline, sample):
    consumer = AsyncMock()
    before = sample("moderation_dlq_total")

    async def send(topic, **kwargs):
        consumer.commit.assert_not_awaited()
        assert topic == DLQ_TOPIC
        assert kwargs["key"] == message.key
        assert kwargs["headers"] == message.headers
        data = json.loads(kwargs["value"])
        assert data["source"] == {"topic": REQUESTS_TOPIC, "partition": 1, "offset": 18}
        assert data["error_type"] == "PermanentModerationError"
        assert data["attempts"] == 1
        assert data["original"] == "invalid json"
        if offline:
            raise KafkaConnectionError()

    producer.send_and_wait.side_effect = send
    process = worker.process_message(Mock(), Mock(), consumer, producer, message)
    if offline:
        with pytest.raises(KafkaConnectionError):
            await process
        consumer.commit.assert_not_awaited()
    else:
        await process
        consumer.commit.assert_awaited_once_with(
            {TopicPartition(REQUESTS_TOPIC, 1): 19}
        )
    assert sample("moderation_dlq_total") - before == int(not offline)
    assert trace_id.get() is None
