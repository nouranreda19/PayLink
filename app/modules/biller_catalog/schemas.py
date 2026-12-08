from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class BillerCreate(BaseModel):
    code: str = Field(min_length=1, max_length=50)
    name: str = Field(min_length=1, max_length=100)
    protocol: str = Field(min_length=1, max_length=50)
    fee_type: Literal["fixed", "percentage", "tiered"]

    fixed_fee: Decimal | None = Field(default=None, ge=0)
    percentage_rate: Decimal | None = Field(default=None, ge=0, le=1)
    min_fee: Decimal | None = Field(default=None, ge=0)

    commission_rate: Decimal = Field(
        default=Decimal("0.40"),
        ge=0,
        le=1,
    )


class BillerUpdate(BaseModel):
    name: str | None = Field(
        default=None,
        min_length=1,
        max_length=100,
    )

    protocol: str | None = Field(
        default=None,
        min_length=1,
        max_length=50,
    )

    fee_type: Literal["fixed", "percentage", "tiered"] | None = None

    fixed_fee: Decimal | None = Field(default=None, ge=0)
    percentage_rate: Decimal | None = Field(default=None, ge=0, le=1)
    min_fee: Decimal | None = Field(default=None, ge=0)
    commission_rate: Decimal | None = Field(default=None, ge=0, le=1)


class BillerResponse(BillerCreate):
    model_config = ConfigDict(from_attributes=True)

    id: str
    is_active: bool


class BillerServiceCreate(BaseModel):
    code: str = Field(min_length=1, max_length=50)
    name: str = Field(min_length=1, max_length=100)
    required_fields_schema: dict[str, Any]


class BillerServiceUpdate(BaseModel):
    name: str | None = Field(
        default=None,
        min_length=1,
        max_length=100,
    )

    required_fields_schema: dict[str, Any] | None = None


class BillerServiceResponse(BillerServiceCreate):
    model_config = ConfigDict(from_attributes=True)

    id: str
    biller_id: str
    is_active: bool