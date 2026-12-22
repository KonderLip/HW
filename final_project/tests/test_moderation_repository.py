from contextlib import nullcontext
from unittest.mock import AsyncMock, Mock, create_autospec, sentinel

import pytest

import settings
from clients.postgres import PostgresModerationStorage
from clients.redis import PredictionCache
from models import ModerationResult
from repositories.moderation import ItemNotFoundError
from services.moderation import model_delay


@pytest.fixture
def storage():
    postgres = create_autospec(PostgresModerationStorage, instance=True)
    postgres.transaction.return_value = nullcontext(sentinel.connection)
    return postgres


@pytest.fixture
def cache():
    return create_autospec(PredictionCache, instance=True)


@pytest.fixture
def result():
    return ModerationResult(
        task_id=7, status="completed", is_violation=False, error_message=None
    )


async def test_result_hit(repository, storage, cache, result):
    cache.get_result.return_value = result

    assert await repository.get_result(7) == result
    cache.get_result.assert_awaited_once_with(7)
    storage.transaction.assert_not_called()
    storage.get_result.assert_not_awaited()
    cache.set_result.assert_not_awaited()


async def test_result_miss(repository, storage, cache, result):
    cache.get_result.return_value = None
    storage.get_result.return_value = result

    assert await repository.get_result(7) == result
    cache.get_result.assert_awaited_once_with(7)
    storage.get_result.assert_awaited_once_with(sentinel.connection, 7)
    cache.set_result.assert_awaited_once_with(result)


async def test_missing_result_is_not_cached(repository, storage, cache):
    cache.get_result.return_value = None
    storage.get_result.return_value = None

    assert await repository.get_result(7) is None
    storage.get_result.assert_awaited_once_with(sentinel.connection, 7)
    cache.set_result.assert_not_awaited()


@pytest.mark.parametrize("approved", [False, True])
async def test_prediction_hit(repository, storage, cache, approved):
    cache.get_prediction.return_value = approved
    predict = AsyncMock()

    assert await repository.get_prediction(11, predict) is approved
    cache.get_prediction.assert_awaited_once_with(11)
    storage.transaction.assert_not_called()
    storage.get_prediction_data.assert_not_awaited()
    predict.assert_not_awaited()
    cache.set_prediction.assert_not_awaited()


async def test_prediction_miss(repository, storage, cache):
    cache.get_prediction.return_value = None
    storage.get_prediction_data.return_value = {
        "is_verified": False,
        "images_qty": 0,
        "is_closed": False,
    }
    predict = AsyncMock(return_value=False)

    assert await repository.get_prediction(11, predict) is False
    cache.get_prediction.assert_awaited_once_with(11)
    storage.get_prediction_data.assert_awaited_once_with(11)
    storage.is_open.assert_awaited_once_with(sentinel.connection, 11)
    predict.assert_awaited_once_with(False, 0)
    cache.set_prediction.assert_awaited_once_with(11, False)


@pytest.mark.parametrize("updated", [True, False])
async def test_complete_task(repository, storage, cache, updated):
    storage.complete_task.return_value = updated

    assert await repository.complete_task(sentinel.connection, 7, 11, False) is updated
    storage.complete_task.assert_awaited_once_with(sentinel.connection, 7, 11, False)
    if updated:
        cache.delete_result.assert_awaited_once_with(7)
    else:
        cache.delete_result.assert_not_awaited()


@pytest.mark.parametrize("updated", [True, False])
async def test_fail_task(repository, storage, cache, updated):
    storage.fail_task.return_value = updated

    await repository.fail_task(sentinel.connection, 7, 11, "timeout")
    storage.fail_task.assert_awaited_once_with(sentinel.connection, 7, 11, "timeout")
    if updated:
        cache.delete_result.assert_awaited_once_with(7)
    else:
        cache.delete_result.assert_not_awaited()


@pytest.mark.parametrize("task_ids", [[], [7, 9]])
async def test_close_invalidates_all_results(repository, storage, cache, task_ids):
    storage.close_item.return_value = task_ids

    await repository.close_item(11)
    storage.close_item.assert_awaited_once_with(sentinel.connection, 11)
    cache.delete_item.assert_awaited_once_with(11, task_ids)


async def test_missing_item_on_close(repository, storage, cache):
    storage.close_item.return_value = None

    with pytest.raises(ItemNotFoundError):
        await repository.close_item(11)
    cache.delete_item.assert_not_awaited()


async def test_model_delay(monkeypatch):
    monkeypatch.setattr(settings, "MODEL_DELAY_MIN_S", 0.5)
    monkeypatch.setattr(settings, "MODEL_DELAY_MAX_S", 2)
    uniform = Mock(return_value=1.5)
    sleep = AsyncMock()
    monkeypatch.setattr("services.moderation.random.uniform", uniform)
    monkeypatch.setattr("services.moderation.asyncio.sleep", sleep)
    await model_delay()
    uniform.assert_called_once_with(0.5, 2)
    sleep.assert_awaited_once_with(1.5)
