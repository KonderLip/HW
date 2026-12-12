import asyncpg

from repositories.items import get_prediction_data
from repositories.moderation import ModerationRepository


class ItemNotFoundError(Exception):
    pass


class ModerationService:
    def __init__(self, repository: ModerationRepository):
        self.repository = repository

    def predict(
        self,
        is_verified_seller: bool,
        images_qty: int,
    ) -> bool:
        if is_verified_seller:
            return True

        return images_qty >= self.repository.min_images_for_unverified()

    async def simple_predict(
        self, connection: asyncpg.Connection, item_id: int
    ) -> bool:
        item = await get_prediction_data(connection, item_id)
        if item is None:
            raise ItemNotFoundError(f"Item {item_id} not found")

        return self.predict(item["is_verified"], item["images_qty"])
