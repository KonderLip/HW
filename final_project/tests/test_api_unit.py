import json
from unittest.mock import AsyncMock, sentinel

import pytest

from dependencies import get_connection
from main import app
from models import ModerationResult
from repositories.moderation import ItemNotFoundError
from routes import moderation


@pytest.fixture
def enqueue(monkeypatch):
    insert = AsyncMock(return_value=12)
    monkeypatch.setattr(moderation, "enqueue", insert)
    monkeypatch.setitem(
        app.dependency_overrides, get_connection, lambda: sentinel.connection
    )
    return insert


async def test_enqueue_only(client, enqueue):
    response = await client.post("/async_predict", json={"item_id": 2})
    assert response.json() == {"task_id": 12, "status": "pending"}
    enqueue.assert_awaited_once_with(sentinel.connection, 2)
    app.state.repository.get_prediction.assert_not_awaited()


async def test_missing_advertisement(client, enqueue):
    enqueue.side_effect = ItemNotFoundError("missing")
    assert (await client.post("/async_predict", json={"item_id": 1})).status_code == 404


@pytest.mark.parametrize("url", ["/close", "/simple_predict", "/async_predict"])
async def test_invalid_body(client, enqueue, invalid_body, url):
    response = await client.post(url, json=invalid_body)
    assert response.status_code == 400
    enqueue.assert_not_awaited()
    app.state.repository.close_item.assert_not_awaited()
    app.state.repository.get_prediction.assert_not_awaited()


async def test_result_and_close(client):
    result = ModerationResult(
        task_id=4, status="completed", is_violation=True, error_message=None
    )
    app.state.repository.get_result.return_value = result
    response = await client.get("/moderation_result/4")
    assert response.json() == result.model_dump()
    response = await client.post("/close", json={"item_id": 2})
    assert response.json() == {"item_id": 2, "is_closed": True}
    app.state.repository.close_item.assert_awaited_once_with(2)


async def test_background_audit(client, logs_dir):
    app.state.repository.get_prediction.return_value = False
    response = await client.post("/simple_predict", json={"item_id": 1})
    assert response.status_code == 200
    row = json.loads((logs_dir / "predictions.jsonl").read_text(encoding="utf-8"))
    assert row["trace_id"] == response.headers["X-Request-ID"]
    assert row["item_id"] == 1 and row["result"] is False
    assert row["endpoint"] == "/simple_predict"
