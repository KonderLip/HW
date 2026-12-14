from typing import Annotated

import asyncpg
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from pydantic import BeforeValidator
from redis.exceptions import RedisError

from dependencies import get_connection, get_moderation_service, get_repository
from repositories.moderation import ItemNotFoundError, ModerationRepository
from schemas import (
    ClosedItem,
    Id,
    ItemRequest,
    ModerationResult,
    PredictRequest,
    TaskCreated,
)
from services.audit import log_prediction
from services.moderation import ModerationService
from services.tasks import enqueue

router = APIRouter()

Repository = Annotated[ModerationRepository, Depends(get_repository)]
Connection = Annotated[asyncpg.Connection, Depends(get_connection)]
Service = Annotated[ModerationService, Depends(get_moderation_service)]


def require_json(request: Request) -> None:
    content_type = request.headers.get("content-type", "")
    media_type = content_type.split(";", 1)[0].strip().lower()
    if media_type != "application/json" and not (
        media_type.startswith("application/") and media_type.endswith("+json")
    ):
        raise HTTPException(status_code=400, detail="Expected JSON content type")


@router.post(
    "/predict",
    response_model=bool,
    response_description="True: approved; False: violation detected",
    dependencies=[Depends(require_json)],
)
async def predict(
    request: PredictRequest,
    service: Service,
    background_tasks: BackgroundTasks,
) -> bool:
    try:
        result = await service.predict(
            is_verified_seller=request.is_verified_seller,
            images_qty=request.images_qty,
        )
    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail="Internal server error",
        ) from exc

    background_tasks.add_task(log_prediction, request.item_id, result, "/predict")
    return result


@router.post(
    "/simple_predict",
    response_model=bool,
    response_description="True: approved; False: violation detected",
    dependencies=[Depends(require_json)],
)
async def simple_predict(
    request: ItemRequest,
    service: Service,
    background_tasks: BackgroundTasks,
) -> bool:
    try:
        result = await service.simple_predict(request.item_id)
    except ItemNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    background_tasks.add_task(
        log_prediction, request.item_id, result, "/simple_predict"
    )
    return result


@router.post("/async_predict", dependencies=[Depends(require_json)])
async def async_predict(request: ItemRequest, connection: Connection) -> TaskCreated:
    try:
        task_id = await enqueue(connection, request.item_id)
    except ItemNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    return TaskCreated(task_id=task_id)


def parse_task_id(value: str) -> int:
    if not value.isascii() or not value.isdecimal():
        raise ValueError("Expected an integer task_id")
    return int(value)


@router.get("/moderation_result/{task_id}")
async def moderation_result(
    task_id: Annotated[Id, BeforeValidator(parse_task_id)], repository: Repository
) -> ModerationResult:
    result = await repository.get_result(task_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Task not found")

    return result


@router.post("/close", dependencies=[Depends(require_json)])
async def close(request: ItemRequest, repository: Repository) -> ClosedItem:
    try:
        await repository.close_item(request.item_id)
    except ItemNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except RedisError as exc:
        raise HTTPException(status_code=503, detail="Cache unavailable") from exc

    return ClosedItem(item_id=request.item_id)
