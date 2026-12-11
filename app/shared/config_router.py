from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.modules.accounts_wallet.models import User
from app.modules.audit.repo.audit_adapter import AuditAdapter
from app.shared.clock import SystemClock
from app.shared.config_schemas import (
    PaymentLimitsUpdate,
    SystemConfigResponse,
    VelocitySettingsUpdate,
)
from app.shared.config_service import ConfigService
from app.shared.database import get_db
from app.shared.ports.audit_service import AuditActor
from app.shared.security.dependencies import require_roles

admin_only = require_roles("ADMIN")

router = APIRouter(
    prefix="/api/v1/config",
    tags=["configuration"],
    dependencies=[Depends(admin_only)],
)


def get_config_service(
    db: Annotated[Session, Depends(get_db)],
) -> ConfigService:
    return ConfigService(
        db=db,
        audit_service=AuditAdapter(db, SystemClock()),
    )


ConfigDependency = Annotated[
    ConfigService,
    Depends(get_config_service),
]

AdminDependency = Annotated[
    User,
    Depends(admin_only),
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
    admin: AdminDependency,
):
    try:
        return service.update_limits(
            min_single_payment=data.min_single_payment,
            max_single_payment=data.max_single_payment,
            basic_daily_limit=data.basic_daily_limit,
            verified_daily_limit=data.verified_daily_limit,
            actor=AuditActor(
                actor_id=str(admin.id),
                actor_role=admin.role,
            ),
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
    admin: AdminDependency,
):
    try:
        return service.update_velocity_settings(
            max_payments=data.max_payments,
            window_seconds=data.window_seconds,
            block_minutes=data.block_minutes,
            actor=AuditActor(
                actor_id=str(admin.id),
                actor_role=admin.role,
            ),
        )

    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=str(exc),
        ) from exc