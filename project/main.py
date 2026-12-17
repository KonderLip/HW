from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from cache import PredictionCache, create_redis
from database import DatabaseUnavailable, create_pool
from observability.middleware import MetricsMiddleware
from postgres import PostgresModerationStorage
from repositories.moderation import ModerationRepository
from routers.health import router as health_router
from routers.moderation import router
from services.moderation import ModelError


@asynccontextmanager
async def lifespan(app: FastAPI):
    async with create_pool() as pool, create_redis() as redis:
        app.state.pool = pool
        app.state.redis = redis
        app.state.repository = ModerationRepository(
            PostgresModerationStorage(pool), PredictionCache(redis)
        )
        yield


app = FastAPI(lifespan=lifespan)
app.add_middleware(MetricsMiddleware)
app.include_router(router)
app.include_router(health_router)


@app.get("/metrics", include_in_schema=False)
def metrics():
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.exception_handler(DatabaseUnavailable)
async def database_unavailable(request: Request, exc: DatabaseUnavailable):
    return JSONResponse(
        status_code=503, content={"detail": "PostgreSQL unavailable, retry later"}
    )


@app.exception_handler(ModelError)
async def model_error(request: Request, exc: ModelError):
    return JSONResponse(
        status_code=503,
        content={
            "detail": f"{exc}. Retry later or use /async_predict with an item_id."
        },
    )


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
