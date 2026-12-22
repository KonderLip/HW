import asyncio
import json
import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import UUID

import pytest
from httpx import ASGITransport, AsyncClient
from prometheus_client import generate_latest

from main import app
from observability.tracing import JsonFormatter, bind_trace, trace_id
from services.moderation import ModerationService
from workers.moderation import process_message
from workers.relay import publish_batch


async def test_request_id(client):
    responses = await asyncio.gather(client.get("/health/live"), client.get("/missing"))
    ids = [UUID(r.headers["X-Request-ID"]) for r in responses]
    assert ids[0] != ids[1]
    invalid = await client.get("/", headers={"X-Request-ID": "x" * 129})
    assert UUID(invalid.headers["X-Request-ID"])
    assert trace_id.get() is None


async def test_concurrent_requests(client):
    barrier = asyncio.Barrier(2)
    seen = {}

    async def read(task_id):
        await asyncio.wait_for(barrier.wait(), 2)
        seen[task_id] = trace_id.get()

    app.state.repository.get_result.side_effect = read
    ids = {1: "request-alpha", 2: "request-beta"}
    responses = await asyncio.gather(
        *(
            client.get(f"/moderation_result/{i}", headers={"X-Request-ID": value})
            for i, value in ids.items()
        )
    )
    assert seen == ids
    assert [r.headers["X-Request-ID"] for r in responses] == list(ids.values())
    assert b"request-alpha" not in generate_latest()
    assert b"trace_id=" not in generate_latest()


async def test_unhandled_exception(client):
    app.state.repository.get_result.side_effect = RuntimeError("failed")
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as http:
        response = await http.get(
            "/moderation_result/1", headers={"X-Request-ID": "broken"}
        )
    assert response.status_code == 500
    assert response.headers["X-Request-ID"] == "broken"
    assert trace_id.get() is None


def test_json_log():
    formatter = JsonFormatter("api")
    record = logging.LogRecord("test", logging.INFO, "", 0, "line 1\nline 2", (), None)
    with bind_trace("outer"):
        with bind_trace("inner"):
            line = formatter.format(record)
            assert len(line.splitlines()) == 1
            assert json.loads(line)["trace_id"] == "inner"
        assert trace_id.get() == "outer"
    assert json.loads(formatter.format(record))["trace_id"] is None


@pytest.mark.integration
async def test_trace_across_outbox_and_worker(
    db_client, item_id, pool, repository, producer, caplog, monkeypatch
):
    caplog.set_level(logging.INFO)
    monkeypatch.setattr(caplog.handler, "formatter", JsonFormatter("test"))
    response = await db_client.post(
        "/async_predict",
        json={"item_id": item_id},
        headers={"X-Request-ID": "moderation-test"},
    )
    assert response.headers["X-Request-ID"] == "moderation-test"
    assert await pool.fetchval("SELECT trace_id FROM outbox") == "moderation-test"
    assert trace_id.get() is None

    assert await publish_batch(pool, producer) == 1
    args, values = producer.send_and_wait.await_args
    assert values["headers"] == [("trace_id", b"moderation-test")]
    assert trace_id.get() is None

    msg = SimpleNamespace(topic=args[0], partition=0, offset=0, **values)
    await process_message(
        pool, ModerationService(repository), AsyncMock(), producer, msg
    )
    assert trace_id.get() is None
    task = await repository.get_result(response.json()["task_id"])
    assert task.status == "completed"

    records = [json.loads(line) for line in caplog.text.splitlines()]
    messages = [r["message"] for r in records if r["trace_id"] == "moderation-test"]
    for marker in ("pending", "moderation.requests", "completed"):
        assert any(marker in message for message in messages)


@pytest.mark.integration
async def test_relay_retry_preserves_trace(db_client, item_id, pool, producer):
    for key in ("a", "b"):
        await db_client.post(
            "/async_predict", json={"item_id": item_id}, headers={"X-Request-ID": key}
        )
    producer.send_and_wait.side_effect = [None, OSError("offline"), None, None]
    with pytest.raises(OSError, match="offline"):
        await publish_batch(pool, producer)
    assert trace_id.get() is None
    assert await publish_batch(pool, producer) == 2
    headers = [
        dict(call.kwargs["headers"]) for call in producer.send_and_wait.await_args_list
    ]
    assert [h["trace_id"] for h in headers] == [b"a", b"b", b"a", b"b"]
    assert trace_id.get() is None
