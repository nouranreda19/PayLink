from datetime import date
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field


class FeeTierCreate(BaseModel):
    min_amount: Decimal = Field(ge=0)
    max_amount: Decimal | None = Field(default=None, ge=0)
    fee_amount: Decimal = Field(ge=0)


class FeeTiersUpdate(BaseModel):
    tiers: list[FeeTierCreate] = Field(min_length=1)


class FeeTierResponse(FeeTierCreate):
    model_config = ConfigDict(from_attributes=True)

    id: str
    biller_id: str


class PromotionCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    start_date: date
    end_date: date


class PromotionResponse(PromotionCreate):
    model_config = ConfigDict(from_attributes=True)

    id: str
    biller_id: str
    is_active: bool