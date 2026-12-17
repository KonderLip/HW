import json
from datetime import datetime
from unittest.mock import AsyncMock

import asyncpg
import pytest

from repositories import outbox
from services.moderation import ModerationService
from services.tasks import enqueue


@pytest.mark.integration
async def test_async_predict(db_client, connection, item_id, monkeypatch):
    predict = AsyncMock()
    monkeypatch.setattr(ModerationService, "simple_predict", predict)
    response = await db_client.post("/async_predict", json={"item_id": item_id})

    assert response.status_code == 200
    task = await connection.fetchrow("SELECT * FROM moderation_results")
    assert response.json() == {"task_id": task["id"], "status": "pending"}
    assert task["item_id"] == item_id
    assert task["status"] == "pending"
    assert task["is_violation"] is task["error_message"] is task["processed_at"] is None
    predict.assert_not_called()

    event = await connection.fetchrow("SELECT * FROM outbox")
    assert event["trace_id"] == response.headers["X-Request-ID"]
    assert event["topic"] == "moderation.requests"
    assert event["key"] == str(item_id)
    assert event["published_at"] is None
    payload = json.loads(event["payload"])
    assert payload["event_id"] == str(event["event_id"])
    assert payload["task_id"] == task["id"]
    assert payload["item_id"] == item_id
    assert datetime.fromisoformat(payload["created_at"]) == task["created_at"]


@pytest.mark.integration
async def test_missing_item(db_client, connection):
    response = await db_client.post("/async_predict", json={"item_id": 1})
    assert response.status_code == 404
    assert await connection.fetchval("SELECT count(*) FROM moderation_results") == 0
    assert await connection.fetchval("SELECT count(*) FROM outbox") == 0


@pytest.mark.integration
async def test_invalid_item_id(db_client, invalid_body):
    response = await db_client.post("/async_predict", json=invalid_body)
    assert response.status_code == 400


@pytest.mark.parametrize("data", [b"", b"{", b'{"item_id":1}'])
@pytest.mark.integration
async def test_invalid_body_or_content_type(db_client, data):
    response = await db_client.post("/async_predict", content=data)
    assert response.status_code == 400


@pytest.mark.integration
async def test_rollback_on_outbox_failure(connection, item_id, monkeypatch):
    async def broken_insert(connection, event, trace_id):
        assert (
            await connection.fetchval(
                "SELECT id FROM moderation_results WHERE id = $1", event.task_id
            )
            == event.task_id
        )
        await connection.execute("INSERT INTO outbox (topic) VALUES ('broken')")

    monkeypatch.setattr(outbox, "add_event", broken_insert)
    with pytest.raises(asyncpg.NotNullViolationError):
        await enqueue(connection, item_id)
    assert await connection.fetchval("SELECT count(*) FROM moderation_results") == 0
    assert await connection.fetchval("SELECT count(*) FROM outbox") == 0


@pytest.mark.parametrize(
    ("status", "violation", "error"),
    [
        ("pending", None, None),
        ("completed", True, None),
        ("completed", False, None),
        ("failed", None, "Ошибка модели"),
    ],
)
@pytest.mark.integration
async def test_moderation_result(
    db_client, connection, repository, item_id, task_id, status, violation, error
):
    if status == "completed":
        await repository.complete_task(connection, task_id, item_id, violation)
    elif status == "failed":
        await repository.fail_task(connection, task_id, item_id, error)

    response = await db_client.get(f"/moderation_result/{task_id}")
    assert response.status_code == 200
    assert response.json() == {
        "task_id": task_id,
        "status": status,
        "is_violation": violation,
        "error_message": error,
    }


@pytest.mark.integration
async def test_missing_task(db_client):
    response = await db_client.get("/moderation_result/1")
    assert response.status_code == 404


@pytest.mark.parametrize(
    "value", ["0", "-1", "abc", "1.5", "1.0", "True", "2147483648"]
)
@pytest.mark.integration
async def test_invalid_task_id(db_client, value):
    response = await db_client.get(f"/moderation_result/{value}")
    assert response.status_code == 400
