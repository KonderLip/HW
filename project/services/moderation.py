import asyncio
import random

import settings
from observability.metrics import (
    MODEL_DURATION,
    MODEL_IN_FLIGHT,
    MODEL_REJECTED,
    PREDICTIONS,
)
from repositories.moderation import ModerationRepository


class ModelError(Exception):
    pass


class ModelTimeout(ModelError):
    pass


class ModelBusy(ModelError):
    pass


def model_slots() -> asyncio.Semaphore | None:
    limit = settings.MODEL_MAX_CONCURRENCY
    return asyncio.Semaphore(limit) if limit else None


async def model_delay() -> None:
    await asyncio.sleep(
        random.uniform(settings.MODEL_DELAY_MIN_S, settings.MODEL_DELAY_MAX_S)
    )


class ModerationService:
    def __init__(
        self, repository: ModerationRepository, slots: asyncio.Semaphore | None = None
    ):
        self.repository = repository
        self.slots = slots

    async def predict(self, is_verified_seller: bool, images_qty: int) -> bool:
        if self.slots is not None:
            try:
                async with asyncio.timeout(settings.MODEL_QUEUE_TIMEOUT_S):
                    await self.slots.acquire()
            except TimeoutError as exc:
                MODEL_REJECTED.inc()
                raise ModelBusy("Model is busy") from exc

        try:
            with MODEL_IN_FLIGHT.track_inprogress(), MODEL_DURATION.time():
                return await self._predict(is_verified_seller, images_qty)
        finally:
            if self.slots is not None:
                self.slots.release()

    async def _predict(self, is_verified_seller: bool, images_qty: int) -> bool:
        try:
            async with asyncio.timeout(settings.MODEL_TIMEOUT_S):
                await model_delay()
                if random.random() < settings.MODEL_FAILURE_RATE:
                    raise ModelError("Model unavailable")
                approved = is_verified_seller or images_qty >= 1
        except TimeoutError as exc:
            PREDICTIONS.labels("timeout").inc()
            raise ModelTimeout("Model timeout") from exc
        except Exception:
            PREDICTIONS.labels("error").inc()
            raise

        PREDICTIONS.labels("ok" if approved else "violation").inc()
        return approved

    async def simple_predict(self, item_id: int) -> bool:
        return await self.repository.get_prediction(item_id, self.predict)
