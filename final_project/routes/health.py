import asyncio

import asyncpg
from fastapi import APIRouter, Request, Response
from redis.exceptions import RedisError

from clients.postgres import acquire

router = APIRouter(prefix="/health")


@router.get("/live")
async def live():
    return {"status": "ok"}


@router.get("/ready")
async def ready(request: Request, response: Response):
    try:
        async with asyncio.timeout(0.5):
            async with acquire(request.app.state.pool) as conn:
                await conn.fetchval("SELECT 1")
    except (OSError, asyncpg.PostgresError, asyncpg.InterfaceError):
        response.status_code = 503
        return {"status": "unavailable", "dependency": "postgres"}

    try:
        async with asyncio.timeout(0.3):
            await request.app.state.redis.ping()
    except (RedisError, OSError):
        return {"status": "degraded", "dependency": "redis"}
    return {"status": "ok"}
