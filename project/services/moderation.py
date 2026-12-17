import asyncio
import random

import settings
from observability.metrics import MODEL_DURATION, PREDICTIONS
from repositories.moderation import ModerationRepository


class ModelError(Exception):
    pass


class ModelTimeout(ModelError):
    pass


async def model_delay() -> None:
    await asyncio.sleep(
        random.uniform(settings.MODEL_DELAY_MIN_S, settings.MODEL_DELAY_MAX_S)
    )


class ModerationService:
    def __init__(self, repository: ModerationRepository):
        self.repository = repository

    async def predict(self, is_verified_seller: bool, images_qty: int) -> bool:
        with MODEL_DURATION.time():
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
