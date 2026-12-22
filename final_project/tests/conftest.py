from pathlib import Path
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import asyncpg
import pytest
from httpx import ASGITransport, AsyncClient
from prometheus_client import REGISTRY

import settings
from clients.postgres import PostgresModerationStorage
from clients.redis import PredictionCache, create_redis
from main import app
from repositories.advertisements import create_item
from repositories.moderation import ModerationRepository
from repositories.users import create_user
from services import moderation
from services.tasks import enqueue
from settings import DATABASE_URL


@pytest.fixture(autouse=True)
def logs_dir(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "LOGS_DIR", tmp_path)
    return tmp_path


@pytest.fixture(autouse=True)
def no_delay(monkeypatch):
    monkeypatch.setattr(moderation, "model_delay", AsyncMock())
    monkeypatch.setattr(settings, "MODEL_FAILURE_RATE", 0)
    monkeypatch.setattr(settings, "MODEL_TIMEOUT_S", 3)


@pytest.fixture
async def cache():
    prefix = f"test:{uuid4().hex}"
    async with create_redis() as redis:
        try:
            yield PredictionCache(redis, prefix)
        finally:
            keys = [key async for key in redis.scan_iter(match=f"{prefix}:*")]
            if keys:
                await redis.delete(*keys)


@pytest.fixture
def storage(pool):
    return PostgresModerationStorage(pool)


@pytest.fixture
def repository(storage, cache):
    return ModerationRepository(storage, cache)


@pytest.fixture
async def pool():
    schema = f"test_{uuid4().hex}"
    async with asyncpg.create_pool(
        DATABASE_URL, min_size=1, server_settings={"search_path": schema}
    ) as pool:
        await pool.execute(f"CREATE SCHEMA {schema}")
        try:
            migrations = Path(__file__).resolve().parents[1] / "db" / "migrations"
            for path in sorted(migrations.glob("V*.sql")):
                await pool.execute(path.read_text(encoding="utf-8"))
            yield pool
        finally:
            await pool.execute(f"DROP SCHEMA {schema} CASCADE")


@pytest.fixture
async def connection(pool):
    async with pool.acquire() as connection:
        yield connection


@pytest.fixture
async def client(monkeypatch):
    monkeypatch.setattr(
        app.state, "model_slots", moderation.model_slots(), raising=False
    )
    monkeypatch.setattr(
        app.state, "repository", Mock(spec=ModerationRepository), raising=False
    )
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        yield client


@pytest.fixture
async def db_client(client, pool, repository, monkeypatch):
    monkeypatch.setattr(app.state, "redis", repository.cache.redis, raising=False)
    app.state.repository = repository
    monkeypatch.setattr(app.state, "pool", pool, raising=False)
    return client


@pytest.fixture
async def make_item(connection):
    async def create(verified=False, images=0):
        seller_id = await create_user(connection, "Иван", "Петров", verified)
        return await create_item(connection, seller_id, "Стол", "Из дуба", 2, images)

    return create


@pytest.fixture
async def item_id(make_item):
    return await make_item()


@pytest.fixture(
    params=[
        {},
        {"item_id": None},
        {"item_id": True},
        {"item_id": "1"},
        {"item_id": 1.0},
        {"item_id": -1},
        {"item_id": 0},
        {"item_id": 2**31},
        {"item_id": 1, "images_qty": 2},
        [1],
        1,
    ]
)
def invalid_body(request):
    return request.param


@pytest.fixture
async def task_id(connection, item_id):
    return await enqueue(connection, item_id)


@pytest.fixture
def producer():
    return AsyncMock()


@pytest.fixture
def sample():
    def read(name: str, **labels) -> float:
        return REGISTRY.get_sample_value(name, labels) or 0

    return read
