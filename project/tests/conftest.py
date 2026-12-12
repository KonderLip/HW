from pathlib import Path
from unittest.mock import AsyncMock
from uuid import uuid4

import asyncpg
import pytest
from httpx import ASGITransport, AsyncClient

import settings
from database import DATABASE_URL
from main import app
from repositories.items import create_item
from repositories.users import create_user
from services.tasks import enqueue


@pytest.fixture(autouse=True)
def logs_dir(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "LOGS_DIR", tmp_path)
    return tmp_path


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
async def client():
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        yield client


@pytest.fixture
async def db_client(client, pool, monkeypatch):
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
