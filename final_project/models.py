from typing import Annotated, Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

Id = Annotated[int, Field(gt=0, le=2_147_483_647)]


class ItemRequest(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    item_id: Id


class ClosedItem(BaseModel):
    item_id: Id
    is_closed: Literal[True] = True


class PredictRequest(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    seller_id: Id
    is_verified_seller: bool
    item_id: Id
    name: str = Field(min_length=1, pattern=r"\S")
    description: str
    category: int
    images_qty: int = Field(ge=0)


class TaskCreated(BaseModel):
    task_id: int
    status: Literal["pending"] = "pending"


class ModerationResult(BaseModel):
    task_id: int
    status: Literal["pending", "completed", "failed"]
    is_violation: bool | None
    error_message: str | None


class ModerationEvent(BaseModel):
    model_config = ConfigDict(strict=True)

    event_id: UUID
    task_id: Id
    item_id: Id
    created_at: AwareDatetime
