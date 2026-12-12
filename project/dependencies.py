from collections.abc import AsyncIterator

import asyncpg
from fastapi import Request

from repositories.moderation import ModerationRepository
from services.moderation import ModerationService


def get_moderation_service() -> ModerationService:
    return ModerationService(ModerationRepository())


async def get_connection(request: Request) -> AsyncIterator[asyncpg.Connection]:
    async with request.app.state.pool.acquire() as connection:
        yield connection
