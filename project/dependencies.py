from collections.abc import AsyncIterator
from typing import Annotated

import asyncpg
from fastapi import Depends, Request

from repositories.moderation import ModerationRepository
from services.moderation import ModerationService


def get_repository(request: Request) -> ModerationRepository:
    return request.app.state.repository


def get_moderation_service(
    repository: Annotated[ModerationRepository, Depends(get_repository)],
) -> ModerationService:
    return ModerationService(repository)


async def get_connection(request: Request) -> AsyncIterator[asyncpg.Connection]:
    async with request.app.state.pool.acquire() as connection:
        yield connection
