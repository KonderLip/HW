import asyncio
from contextlib import AsyncExitStack
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from redis.exceptions import ConnectionError

import settings
from main import app
from observability.middleware import MetricsMiddleware
from scripts import seed
from services import moderation


async def test_path_template(client, sample):
    app.state.repository.get_result.return_value = None
    route = "/moderation_result/{task_id}"
    labels = {"method": "GET", "path": route, "status": "404"}
    before = sample("http_requests_total", **labels)
    count = sample("http_request_duration_seconds_count", method="GET", path=route)
    for i in [1, 2]:
        assert (await client.get(f"/moderation_result/{i}")).status_code == 404
    assert sample("http_requests_total", **labels) - before == 2
    assert (
        sample("http_request_duration_seconds_count", method="GET", path=route) - count
        == 2
    )


async def test_unmatched(client, sample):
    labels = {"method": "GET", "path": "unmatched", "status": "404"}
    before = sample("http_requests_total", **labels)
    assert (await client.get("/missing/123")).status_code == 404
    assert sample("http_requests_total", **labels) - before == 1


async def test_unknown_method_is_bounded(client, sample):
    labels = {"path": "unmatched", "status": "404", "method": "OTHER"}
    before = sample("http_requests_total", **labels)
    for method in ["MISSING", "CUSTOM"]:
        assert (await client.request(method, "/absent")).status_code == 404
    assert sample("http_requests_total", **labels) - before == 2


async def test_middleware_exception(sample):
    broken = FastAPI()
    broken.add_middleware(MetricsMiddleware)
    active = sample("http_in_flight_requests")

    @broken.get("/broken")
    async def fail():
        assert sample("http_in_flight_requests") - active == 1
        raise RuntimeError("broken handler")

    labels = {"method": "GET", "path": "/broken", "status": "500"}
    before = sample("http_requests_total", **labels)
    async with AsyncClient(
        transport=ASGITransport(app=broken), base_url="http://test"
    ) as client:
        with pytest.raises(RuntimeError, match="broken handler"):
            await client.get("/broken")
    assert sample("http_requests_total", **labels) - before == 1
    assert sample("http_in_flight_requests") - active == 0


async def test_live_and_metrics(client, sample, monkeypatch):
    assert (await client.get("/")).status_code == 200
    monkeypatch.setattr(app.state, "pool", None, raising=False)
    monkeypatch.setattr(app.state, "redis", None, raising=False)
    for path in ["/metrics", "/health/live"]:
        labels = {"method": "GET", "path": path, "status": "200"}
        before = sample("http_requests_total", **labels)
        response = await client.get(path)
        assert response.status_code == 200
        if path == "/metrics":
            assert "http_request_duration_seconds_bucket" in response.text
        assert sample("http_requests_total", **labels) - before == 0


@pytest.mark.parametrize(
    ("pg_ok", "redis_ok", "code", "status", "dependency"),
    [
        (True, True, 200, "ok", None),
        (True, False, 200, "degraded", "redis"),
        (False, True, 503, "unavailable", "postgres"),
        (False, False, 503, "unavailable", "postgres"),
    ],
)
async def test_ready(
    client, pg_ok, redis_ok, code, status, dependency, monkeypatch, sample
):
    pool = AsyncMock()
    redis = AsyncMock()
    if not pg_ok:
        pool.acquire.side_effect = OSError("offline")
    if not redis_ok:
        redis.ping.side_effect = ConnectionError()
    monkeypatch.setattr(app.state, "pool", pool, raising=False)
    monkeypatch.setattr(app.state, "redis", redis, raising=False)
    labels = {"method": "GET", "path": "/health/ready", "status": str(code)}
    before = sample("http_requests_total", **labels)
    response = await client.get("/health/ready")
    assert response.status_code == code
    assert response.json()["status"] == status
    assert response.json().get("dependency") == dependency
    assert sample("http_requests_total", **labels) - before == 0
    if pg_ok:
        pool.acquire.return_value.fetchval.assert_awaited_once_with("SELECT 1")


@pytest.mark.parametrize(("failure", "outcome"), [(0, "timeout"), (1, "error")])
async def test_model_failure(client, monkeypatch, sample, failure, outcome):
    if not failure:
        monkeypatch.setattr(moderation, "model_delay", asyncio.Event().wait)
    monkeypatch.setattr(settings, "MODEL_TIMEOUT_S", 0.01)
    monkeypatch.setattr(settings, "MODEL_FAILURE_RATE", failure)
    before = sample("model_predictions_total", result=outcome)
    duration = sample("model_prediction_duration_seconds_count")
    response = await client.post(
        "/predict",
        json={
            "seller_id": 2,
            "item_id": 4,
            "is_verified_seller": False,
            "images_qty": 0,
            "name": "Desk",
            "description": "Oak",
            "category": 2,
        },
    )
    assert response.status_code == 503
    assert "/async_predict" in response.json()["detail"]
    assert sample("model_predictions_total", result=outcome) - before == 1
    assert sample("model_prediction_duration_seconds_count") - duration == 1


@pytest.mark.integration
async def test_simple_timeout(db_client, item_id, sample, monkeypatch):
    monkeypatch.setattr(moderation, "model_delay", asyncio.Event().wait)
    monkeypatch.setattr(settings, "MODEL_TIMEOUT_S", 0.01)
    before = sample("model_predictions_total", result="timeout")
    response = await db_client.post("/simple_predict", json={"item_id": item_id})
    assert response.status_code == 503
    assert sample("model_predictions_total", result="timeout") - before == 1


@pytest.mark.integration
async def test_redis_recovery(db_client, item_id, sample, cache, monkeypatch):
    body = {"item_id": item_id}
    errors = sample("cache_requests_total", result="error")
    with monkeypatch.context() as patch:
        for method in ("get", "set"):
            patch.setattr(cache.redis, method, AsyncMock(side_effect=ConnectionError()))
        assert (await db_client.post("/simple_predict", json=body)).status_code == 200
    assert sample("cache_requests_total", result="error") - errors == 2

    misses = sample("cache_requests_total", result="miss")
    hits = sample("cache_requests_total", result="hit")
    model = sample("model_predictions_total", result="violation")
    for _ in range(2):
        assert (await db_client.post("/simple_predict", json=body)).json() is False
    assert sample("cache_requests_total", result="miss") - misses == 1
    assert sample("cache_requests_total", result="hit") - hits == 1
    assert sample("model_predictions_total", result="violation") - model == 1


@pytest.mark.integration
async def test_pool_exhaustion(db_client, pool, item_id, monkeypatch, sample):
    monkeypatch.setattr(settings, "PG_POOL_ACQUIRE_TIMEOUT_S", 0.02)
    before = sample("pg_pool_timeouts_total")
    async with AsyncExitStack() as stack:
        used = pool.get_size() - pool.get_idle_size()
        for _ in range(pool.get_max_size() - used):
            await stack.enter_async_context(pool.acquire())
        async with asyncio.timeout(1):
            response = await db_client.post(
                "/simple_predict", json={"item_id": item_id}
            )
            assert response.status_code == 503
            assert (await db_client.get("/health/ready")).status_code == 503
    assert sample("pg_pool_timeouts_total") - before == 2
    assert (await db_client.get("/health/ready")).status_code == 200


@pytest.mark.integration
async def test_seed_is_repeatable(connection, monkeypatch):
    monkeypatch.setattr(seed, "COUNT", 10)
    ids = await seed.seed(connection)
    assert len(set(ids)) == 10
    assert await seed.seed(connection) == ids
    await connection.execute(
        "UPDATE advertisements SET is_closed = TRUE WHERE id = $1", ids[0]
    )
    updated = await seed.seed(connection)
    assert len(updated) == 10
    assert ids[0] not in updated


@pytest.mark.integration
async def test_model_failure_is_not_cached(db_client, item_id, sample, monkeypatch):
    monkeypatch.setattr(settings, "MODEL_FAILURE_RATE", 1)
    before = sample("model_predictions_total", result="error")
    for _ in range(2):
        response = await db_client.post("/simple_predict", json={"item_id": item_id})
        assert response.status_code == 503
    assert sample("model_predictions_total", result="error") - before == 2
