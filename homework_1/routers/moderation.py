from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from dependencies import get_moderation_service
from services.moderation import ModerationService

router = APIRouter()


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
    service: Annotated[ModerationService, Depends(get_moderation_service)],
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
