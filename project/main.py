from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from cache import PredictionCache, create_redis
from database import create_pool
from postgres import PostgresModerationStorage
from repositories.moderation import ModerationRepository
from routers.moderation import router


@asynccontextmanager
async def lifespan(app: FastAPI):
    async with create_pool() as pool, create_redis() as redis:
        app.state.pool = pool
        app.state.repository = ModerationRepository(
            PostgresModerationStorage(pool), PredictionCache(redis)
        )
        yield


app = FastAPI(lifespan=lifespan)
app.include_router(router)


@app.get("/")
async def root():
    return {"message": "Hello World"}


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    errors = [
        {key: error[key] for key in ("loc", "msg", "type")} for error in exc.errors()
    ]
    return JSONResponse(
        status_code=400,
        content=jsonable_encoder({"detail": errors}),
    )
