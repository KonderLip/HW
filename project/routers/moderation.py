from typing import Annotated

import asyncpg
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from dependencies import get_connection, get_moderation_service
from services.moderation import ItemNotFoundError, ModerationService

router = APIRouter()

Connection = Annotated[asyncpg.Connection, Depends(get_connection)]
Service = Annotated[ModerationService, Depends(get_moderation_service)]
Id = Annotated[int, Field(gt=0, le=2_147_483_647)]


class ItemRequest(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    item_id: Id


class PredictRequest(BaseModel):
    model_config = ConfigDict(strict=True)

    seller_id: int
    is_verified_seller: bool
    item_id: int
    name: str = Field(min_length=1)
    description: str
    category: int
    images_qty: int = Field(ge=0)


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
) -> bool:
    try:
        return service.predict(
            is_verified_seller=request.is_verified_seller,
            images_qty=request.images_qty,
        )
    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail="Internal server error",
        ) from exc


@router.post(
    "/simple_predict",
    response_model=bool,
    response_description="True: approved; False: violation detected",
    dependencies=[Depends(require_json)],
)
async def simple_predict(
    request: ItemRequest, connection: Connection, service: Service
) -> bool:
    try:
        return await service.simple_predict(connection, request.item_id)
    except ItemNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
