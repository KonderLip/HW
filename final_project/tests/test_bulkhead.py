import asyncio
from unittest.mock import Mock

import pytest

import settings
from main import app
from services import moderation
from services.moderation import ModelBusy, ModelError, ModerationService


@pytest.fixture
def slot(client, monkeypatch):
    monkeypatch.setattr(settings, "MODEL_MAX_CONCURRENCY", 1)
    monkeypatch.setattr(settings, "MODEL_QUEUE_TIMEOUT_S", 0.01)
    slots = moderation.model_slots()
    app.state.model_slots = slots
    return slots


@pytest.fixture
def body():
    return {
        "item_id": 1,
        "seller_id": 1,
        "is_verified_seller": False,
        "name": "Desk",
        "description": "",
        "category": 2,
        "images_qty": 1,
    }


async def test_reject_then_recover(client, slot, body, sample):
    rejected = sample("model_rejected_total")
    calls = sample("model_prediction_duration_seconds_count")
    async with slot:
        response = await client.post("/predict", json=body)
    assert response.status_code == 503
    assert response.headers["Retry-After"] == "1"
    assert sample("model_rejected_total") - rejected == 1
    assert sample("model_prediction_duration_seconds_count") - calls == 0
    assert (await client.post("/predict", json=body)).status_code == 200


@pytest.mark.integration
async def test_shared_limit_and_cache(
    db_client, slot, body, item_id, cache, sample, monkeypatch
):
    entered = asyncio.Event()
    finish = asyncio.Event()

    async def slow_model():
        entered.set()
        await finish.wait()

    monkeypatch.setattr(moderation, "model_delay", slow_model)
    active = sample("model_in_flight")
    rejected = sample("model_rejected_total")
    first = asyncio.create_task(db_client.post("/predict", json=body))
    try:
        await asyncio.wait_for(entered.wait(), 2)
        assert sample("model_in_flight") - active == 1
        result = await db_client.post("/simple_predict", json={"item_id": item_id})
        assert result.status_code == 503
        assert result.headers["Retry-After"] == "1"

        await cache.set_prediction(item_id, False)
        hit = await db_client.post("/simple_predict", json={"item_id": item_id})
        assert hit.status_code == 200 and hit.json() is False
        assert sample("model_rejected_total") - rejected == 1
    finally:
        finish.set()
        await first
    assert first.result().status_code == 200
    assert sample("model_in_flight") - active == 0
    assert not slot.locked()


@pytest.mark.parametrize("failure", ["timeout", "error", "cancel"])
async def test_release_on_failure(slot, monkeypatch, failure, sample):
    active = sample("model_in_flight")
    service = ModerationService(Mock(), slot)
    entered = asyncio.Event()

    async def stalled():
        entered.set()
        await asyncio.Event().wait()

    if failure == "error":
        monkeypatch.setattr(settings, "MODEL_FAILURE_RATE", 1)
    else:
        monkeypatch.setattr(moderation, "model_delay", stalled)
        if failure == "timeout":
            monkeypatch.setattr(settings, "MODEL_TIMEOUT_S", 0.01)
    job = asyncio.create_task(service.predict(False, 1))
    if failure == "cancel":
        await asyncio.wait_for(entered.wait(), 1)
        job.cancel()
    with pytest.raises(asyncio.CancelledError if failure == "cancel" else ModelError):
        await job
    assert not slot.locked()
    assert sample("model_in_flight") - active == 0


async def test_no_queue_and_no_limit_for_worker(slot, monkeypatch):
    monkeypatch.setattr(settings, "MODEL_QUEUE_TIMEOUT_S", 0)
    service = ModerationService(Mock(), slot)
    assert await service.predict(False, 1)
    async with slot:
        with pytest.raises(ModelBusy):
            await service.predict(False, 1)
        assert await ModerationService(Mock()).predict(False, 1)
    monkeypatch.setattr(settings, "MODEL_MAX_CONCURRENCY", 0)
    assert moderation.model_slots() is None


async def test_waiter_acquires_released_slot(slot, monkeypatch, sample):
    monkeypatch.setattr(settings, "MODEL_QUEUE_TIMEOUT_S", 1)
    service = ModerationService(Mock(), slot)
    rejected = sample("model_rejected_total")
    async with slot:
        waiting = asyncio.create_task(service.predict(False, 1))
        await asyncio.sleep(0)
        assert not waiting.done()
    assert await waiting
    assert not slot.locked()
    assert sample("model_rejected_total") - rejected == 0
