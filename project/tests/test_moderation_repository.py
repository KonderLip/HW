from unittest.mock import AsyncMock, MagicMock, Mock

import pytest

from cache import PredictionCache
from repositories.moderation import ModerationRepository
from schemas import ModerationResult
from services.moderation import model_delay


@pytest.fixture
def connection():
    conn = MagicMock()
    conn.fetchrow = AsyncMock()
    conn.fetchval = AsyncMock()
    conn.fetch = AsyncMock()
    conn.execute = AsyncMock()
    return conn


@pytest.fixture
def repository(connection):
    pool = MagicMock()
    pool.acquire.return_value.__aenter__.return_value = connection
    return ModerationRepository(pool, AsyncMock(spec=PredictionCache))


@pytest.fixture
def result():
    return ModerationResult(
        task_id=7, status="completed", is_violation=False, error_message=None
    )


async def test_result_hit(repository, result):
    repository.cache.get_result.return_value = result

    assert await repository.get_result(7) == result
    repository.cache.get_result.assert_awaited_once_with(7)
    repository.pool.acquire.assert_not_called()
    repository.cache.set_result.assert_not_awaited()


async def test_result_miss(repository, connection, result):
    repository.cache.get_result.return_value = None
    connection.fetchrow.return_value = result.model_dump()

    assert await repository.get_result(7) == result
    repository.cache.get_result.assert_awaited_once_with(7)
    assert connection.fetchrow.await_args.args[1:] == (7,)
    repository.cache.set_result.assert_awaited_once_with(result)


async def test_missing_result_is_not_cached(repository, connection):
    repository.cache.get_result.return_value = None
    connection.fetchrow.return_value = None

    assert await repository.get_result(7) is None
    repository.cache.set_result.assert_not_awaited()


@pytest.mark.parametrize("approved", [False, True])
async def test_prediction_hit(repository, approved):
    repository.cache.get_prediction.return_value = approved
    predict = AsyncMock()

    assert await repository.get_prediction(11, predict) is approved
    repository.cache.get_prediction.assert_awaited_once_with(11)
    repository.pool.acquire.assert_not_called()
    predict.assert_not_awaited()
    repository.cache.set_prediction.assert_not_awaited()


async def test_prediction_miss(repository, connection):
    repository.cache.get_prediction.return_value = None
    connection.fetchrow.return_value = {
        "is_verified": False,
        "images_qty": 0,
        "is_closed": False,
    }
    predict = AsyncMock(return_value=False)

    assert await repository.get_prediction(11, predict) is False
    repository.cache.get_prediction.assert_awaited_once_with(11)
    assert connection.fetchrow.await_args.args[1:] == (11,)
    predict.assert_awaited_once_with(False, 0)
    repository.cache.set_prediction.assert_awaited_once_with(11, False)


@pytest.mark.parametrize("success", [True, False])
async def test_status_change_invalidates_task(repository, connection, success):
    connection.fetchval.return_value = 7
    if success:
        await repository.complete_task(connection, 7, 11, False)
    else:
        await repository.fail_task(connection, 7, 11, "timeout")

    repository.cache.delete_result.assert_awaited_once_with(7)


async def test_close_invalidates_all_results(repository, connection):
    connection.fetchval.return_value = 11
    connection.fetch.return_value = [{"id": 7}, {"id": 9}]
    await repository.close_item(11)
    repository.cache.delete_item.assert_awaited_once_with(11, [7, 9])


async def test_model_delay(monkeypatch):
    uniform = Mock(return_value=1.5)
    sleep = AsyncMock()
    monkeypatch.setattr("services.moderation.random.uniform", uniform)
    monkeypatch.setattr("services.moderation.asyncio.sleep", sleep)
    await model_delay()
    uniform.assert_called_once_with(0.1, 6.0)
    sleep.assert_awaited_once_with(1.5)
