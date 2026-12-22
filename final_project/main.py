import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from clients.postgres import DatabaseUnavailable, PostgresModerationStorage, create_pool
from clients.redis import PredictionCache, create_redis
from observability.middleware import MetricsMiddleware, TraceMiddleware
from observability.tracing import bind_trace, configure_logging
from repositories.moderation import ItemNotFoundError, ModerationRepository
from routes.health import router as health_router
from routes.moderation import router
from services.moderation import ModelBusy, ModelError, model_slots


@asynccontextmanager
async def lifespan(app: FastAPI):
    configure_logging("api")
    app.state.model_slots = model_slots()
    async with create_pool() as pool, create_redis() as redis:
        app.state.pool = pool
        app.state.redis = redis
        app.state.repository = ModerationRepository(
            PostgresModerationStorage(pool), PredictionCache(redis)
        )
        yield


app = FastAPI(title="Модерация объявлений", lifespan=lifespan)
app.add_middleware(MetricsMiddleware)
app.add_middleware(TraceMiddleware)
app.include_router(router)
app.include_router(health_router)


@app.get("/metrics", include_in_schema=False)
def metrics():
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.exception_handler(ItemNotFoundError)
async def missing_item(request: Request, exc: ItemNotFoundError):
    return JSONResponse(status_code=404, content={"detail": str(exc)})


@app.exception_handler(DatabaseUnavailable)
async def database_unavailable(request: Request, exc: DatabaseUnavailable):
    return JSONResponse(
        status_code=503, content={"detail": "PostgreSQL unavailable, retry later"}
    )


@app.exception_handler(ModelError)
async def model_error(request: Request, exc: ModelError):
    return JSONResponse(
        status_code=503,
        headers={"Retry-After": "1"} if isinstance(exc, ModelBusy) else None,
        content={
            "detail": f"{exc}. Retry later or use /async_predict with an item_id."
        },
    )


@app.exception_handler(Exception)
async def unexpected_error(request: Request, exc: Exception):
    # Необработанные ошибки Starlette возвращает уже за пределами middleware.
    with bind_trace(request.state.trace_id):
        logging.getLogger(__name__).exception("Необработанная ошибка API", exc_info=exc)
    return JSONResponse(
        status_code=500,
        content={"detail": "Internal server error"},
        headers={"X-Request-ID": request.state.trace_id},
    )


@app.get("/")
async def root():
    return {"service": "moderation", "docs": "/docs"}


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    errors = [
        {key: error[key] for key in ("loc", "msg", "type")} for error in exc.errors()
    ]
    return JSONResponse(
        status_code=400,
        content=jsonable_encoder({"detail": errors}),
    )
