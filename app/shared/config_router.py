from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.shared.config_schemas import (
    PaymentLimitsUpdate,
    SystemConfigResponse,
    VelocitySettingsUpdate,
)
from app.shared.config_service import ConfigService
from app.shared.database import get_db

router = APIRouter(
    prefix="/api/v1/config",
    tags=["configuration"],
)


def get_config_service(
    db: Annotated[Session, Depends(get_db)],
) -> ConfigService:
    return ConfigService(db)


ConfigDependency = Annotated[
    ConfigService,
    Depends(get_config_service),
]


@router.get(
    "",
    response_model=SystemConfigResponse,
)
def get_config(service: ConfigDependency):
    try:
        return service.get_config()

    except ValueError as exc:
        raise HTTPException(
            status_code=404,
            detail=str(exc),
        ) from exc


@router.patch(
    "/limits",
    response_model=SystemConfigResponse,
)
def update_limits(
    data: PaymentLimitsUpdate,
    service: ConfigDependency,
):
    try:
        return service.update_limits(
            min_single_payment=data.min_single_payment,
            max_single_payment=data.max_single_payment,
            basic_daily_limit=data.basic_daily_limit,
            verified_daily_limit=data.verified_daily_limit,
        )

    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=str(exc),
        ) from exc


@router.patch(
    "/velocity",
    response_model=SystemConfigResponse,
)
def update_velocity_settings(
    data: VelocitySettingsUpdate,
    service: ConfigDependency,
):
    try:
        return service.update_velocity_settings(
            max_payments=data.max_payments,
            window_seconds=data.window_seconds,
            block_minutes=data.block_minutes,
        )

    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=str(exc),
        ) from exc