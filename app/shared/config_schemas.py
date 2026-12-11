from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field


class PaymentLimitsUpdate(BaseModel):
    min_single_payment: Decimal = Field(gt=0)
    max_single_payment: Decimal = Field(gt=0)
    basic_daily_limit: Decimal = Field(gt=0)
    verified_daily_limit: Decimal = Field(gt=0)


class VelocitySettingsUpdate(BaseModel):
    max_payments: int = Field(gt=0)
    window_seconds: int = Field(gt=0)
    block_minutes: int = Field(gt=0)


class SystemConfigResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str

    min_single_payment: Decimal
    max_single_payment: Decimal

    basic_daily_limit: Decimal
    verified_daily_limit: Decimal

    velocity_max_payments: int
    velocity_window_seconds: int
    velocity_block_minutes: int

    live_biller_timeout_seconds: int
    async_callback_timeout_seconds: int

    idempotency_retention_hours: int

    updated_at: datetime