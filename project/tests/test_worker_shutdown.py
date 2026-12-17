import asyncio
import signal
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, Mock, call

import pytest
from aiokafka import TopicPartition

from jobs import kafka
from jobs import moderation_worker as worker


@pytest.fixture
def clients(monkeypatch, producer):
    consumer = AsyncMock()
    monkeypatch.setattr(kafka, "AIOKafkaProducer", Mock(return_value=producer))
    monkeypatch.setattr(worker, "AIOKafkaConsumer", Mock(return_value=consumer))
    return consumer, producer


@pytest.mark.parametrize("sig", [signal.SIGTERM, signal.SIGINT])
@pytest.mark.integration
async def test_shutdown_during_prediction(
    monkeypatch, pool, task_id, clients, connection, sig, cache
):
    consumer, producer = clients
    handlers = {}
    monkeypatch.setattr(signal, "signal", handlers.__setitem__)
    context = MagicMock()
    context.__aenter__.return_value = pool
    monkeypatch.setattr(worker, "create_pool", lambda: context)

    raw = await connection.fetchval("SELECT payload FROM outbox")
    msg = SimpleNamespace(
        topic="moderation.requests",
        partition=1,
        offset=8,
        headers=[],
        value=raw.encode(),
    )
    partition = TopicPartition(msg.topic, msg.partition)
    consumer.getmany.side_effect = [{partition: [msg]}]

    async def predict(self, item_id):
        handlers[sig](sig, None)
        await asyncio.sleep(0)
        return True

    monkeypatch.setattr(worker.ModerationService, "simple_predict", predict)
    monkeypatch.setattr(worker, "PredictionCache", lambda redis: cache)

    order = Mock()
    order.attach_mock(consumer.commit, "commit")
    order.attach_mock(consumer.stop, "close_consumer")
    order.attach_mock(producer.stop, "close_producer")
    await asyncio.wait_for(worker.main(), timeout=2)

    assert (
        await connection.fetchval(
            "SELECT status FROM moderation_results WHERE id = $1", task_id
        )
        == "completed"
    )
    consumer.getmany.assert_awaited_once()
    assert order.mock_calls == [
        call.commit({partition: 9}),
        call.close_consumer(),
        call.close_producer(),
    ]


async def test_shutdown_while_waiting(clients):
    consumer, producer = clients
    stop = asyncio.Event()

    async def poll(**kwargs):
        stop.set()
        return {TopicPartition("moderation.requests", 0): [object()]}

    consumer.getmany.side_effect = poll
    await worker.consume(Mock(), Mock(), stop)

    consumer.commit.assert_not_awaited()
    consumer.stop.assert_awaited_once()
    producer.stop.assert_awaited_once()
