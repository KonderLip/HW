import asyncio
import random

import asyncpg

from repositories.moderation import ModerationRepository


async def model_delay() -> None:
    await asyncio.sleep(random.uniform(0.1, 6.0))


class ModerationService:
    def __init__(self, repository: ModerationRepository):
        self.repository = repository

    async def predict(self, is_verified_seller: bool, images_qty: int) -> bool:
        await model_delay()
        return is_verified_seller or images_qty >= 1

    async def simple_predict(
        self, item_id: int, connection: asyncpg.Connection | None = None
    ) -> bool:
        return await self.repository.get_prediction(item_id, self.predict, connection)
