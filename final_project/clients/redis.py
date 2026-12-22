import logging

from redis.asyncio import Redis
from redis.asyncio.retry import Retry
from redis.backoff import NoBackoff
from redis.exceptions import RedisError

from models import ModerationResult
from observability.metrics import CACHE_REQUESTS
from settings import REDIS_URL

logger = logging.getLogger(__name__)

# Пять минут покрывают повторные проверки объявления, но ограничивают
# срок хранения решения, если признаки были изменены напрямую в БД.
PREDICTION_TTL = 300
# Завершённые задачи уже не меняются. Десять минут хватает на повторные
# запросы клиента. pending нужен только для коротких серий опросов.
RESULT_TTL = 600
PENDING_TTL = 2


def create_redis() -> Redis:
    return Redis.from_url(
        REDIS_URL,
        decode_responses=True,
        socket_connect_timeout=0.15,
        socket_timeout=0.15,
        retry=Retry(NoBackoff(), 0),
    )


class PredictionCache:
    def __init__(self, redis: Redis, prefix: str = "moderation"):
        self.redis = redis
        self.prefix = prefix
        self.pending_deletes: set[str] = set()

    async def _get(self, key: str) -> str | None:
        try:
            if self.pending_deletes:
                await self._delete()
                if key in self.pending_deletes:
                    return None
            value = await self.redis.get(key)
            CACHE_REQUESTS.labels("hit" if value is not None else "miss").inc()
            return value
        except (RedisError, OSError, UnicodeError) as exc:
            CACHE_REQUESTS.labels("error").inc()
            logger.warning("Ошибка чтения Redis: %s", exc)
            return None

    async def _set(self, key: str, value: str, ttl: int) -> None:
        try:
            await self.redis.set(key, value, ex=ttl)
        except (RedisError, OSError, UnicodeError) as exc:
            CACHE_REQUESTS.labels("error").inc()
            logger.warning("Ошибка записи Redis: %s", exc)

    async def get_prediction(self, item_id: int) -> bool | None:
        value = await self._get(f"{self.prefix}:item:{item_id}")
        return {"1": True, "0": False}.get(value)

    async def set_prediction(self, item_id: int, approved: bool) -> None:
        await self._set(
            f"{self.prefix}:item:{item_id}", "1" if approved else "0", PREDICTION_TTL
        )

    async def get_result(self, task_id: int) -> ModerationResult | None:
        raw = await self._get(f"{self.prefix}:task:{task_id}")
        if raw is None:
            return None
        try:
            return ModerationResult.model_validate_json(raw)
        except ValueError:
            logger.warning("Неверный формат результата задачи %s", task_id)
            return None

    async def set_result(self, result: ModerationResult) -> None:
        ttl = PENDING_TTL if result.status == "pending" else RESULT_TTL
        await self._set(
            f"{self.prefix}:task:{result.task_id}", result.model_dump_json(), ttl
        )

    async def _delete(self, *keys: str) -> None:
        # Если Redis был недоступен, повторяем сброс перед следующим чтением.
        batch = self.pending_deletes.union(keys)
        try:
            await self.redis.delete(*batch)
        except (RedisError, OSError, UnicodeError) as exc:
            CACHE_REQUESTS.labels("error").inc()
            logger.warning("Ошибка удаления из Redis: %s", exc)
            self.pending_deletes.update(keys)
        else:
            self.pending_deletes.difference_update(batch)

    async def delete_result(self, task_id: int) -> None:
        await self._delete(f"{self.prefix}:task:{task_id}")

    async def delete_item(self, item_id: int, task_ids: list[int]) -> None:
        keys = [f"{self.prefix}:task:{task_id}" for task_id in task_ids]
        await self._delete(f"{self.prefix}:item:{item_id}", *keys)
