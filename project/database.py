import os

import asyncpg

DATABASE_URL = os.getenv(
    "DATABASE_URL", "postgresql://postgres:postgres@localhost:5435/hw"
)


def create_pool() -> asyncpg.Pool:
    return asyncpg.create_pool(
        DATABASE_URL, min_size=0, max_size=10, timeout=5, command_timeout=10
    )
