from collections.abc import AsyncIterator
from typing import Annotated

import asyncpg
from fastapi import Depends, Request

from clients.postgres import acquire
from repositories.moderation import ModerationRepository
from services.moderation import ModerationService


async def get_repository(request: Request) -> ModerationRepository:
    return request.app.state.repository


async def get_moderation_service(
    request: Request,
    repository: Annotated[ModerationRepository, Depends(get_repository)],
) -> ModerationService:
    return ModerationService(repository, request.app.state.model_slots)


async def get_connection(request: Request) -> AsyncIterator[asyncpg.Connection]:
    async with acquire(request.app.state.pool) as connection:
        yield connection
