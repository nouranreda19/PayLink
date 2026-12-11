from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.modules.accounts_wallet.models import User
from app.modules.audit.repo.audit_adapter import AuditAdapter
from app.modules.fees.fee_tier_service import FeeTierService
from app.modules.fees.promotion_service import PromotionService
from app.modules.fees.schemas import (
    FeeTierResponse,
    FeeTiersUpdate,
    PromotionCreate,
    PromotionResponse,
)
from app.shared.clock import SystemClock
from app.shared.database import get_db
from app.shared.ports.audit_service import AuditActor
from app.shared.security.dependencies import require_roles

router = APIRouter(
    prefix="/api/v1/fees",
    tags=["fees"],
)

admin_only = require_roles("ADMIN")


def get_fee_tier_service(
    db: Annotated[Session, Depends(get_db)],
) -> FeeTierService:
    return FeeTierService(
        db=db,
        audit_service=AuditAdapter(db, SystemClock()),
    )


def get_promotion_service(
    db: Annotated[Session, Depends(get_db)],
) -> PromotionService:
    return PromotionService(
        db=db,
        audit_service=AuditAdapter(db, SystemClock()),
    )


FeeTierDependency = Annotated[
    FeeTierService,
    Depends(get_fee_tier_service),
]


PromotionDependency = Annotated[
    PromotionService,
    Depends(get_promotion_service),
]


AdminDependency = Annotated[
    User,
    Depends(admin_only),
]


def get_audit_actor(admin: User) -> AuditActor:
    return AuditActor(
        actor_id=str(admin.id),
        actor_role=admin.role,
    )


# ==================== Fee Tiers ====================


@router.get(
    "/billers/{biller_id}/tiers",
    response_model=list[FeeTierResponse],
)
def list_tiers(
    biller_id: UUID,
    service: FeeTierDependency,
):
    return service.list_tiers(biller_id)


@router.put(
    "/billers/{biller_id}/tiers",
    response_model=list[FeeTierResponse],
)
def replace_tiers(
    biller_id: UUID,
    data: FeeTiersUpdate,
    service: FeeTierDependency,
    admin: AdminDependency,
):
    try:
        tiers = [
            (
                tier.min_amount,
                tier.max_amount,
                tier.fee_amount,
            )
            for tier in data.tiers
        ]

        return service.replace_tiers(
            biller_id,
            tiers,
            actor=get_audit_actor(admin),
        )

    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=str(exc),
        ) from exc


# ==================== Promotions ====================


@router.post(
    "/billers/{biller_id}/promotions",
    response_model=PromotionResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_promotion(
    biller_id: UUID,
    data: PromotionCreate,
    service: PromotionDependency,
    admin: AdminDependency,
):
    try:
        return service.create_promotion(
            biller_id=biller_id,
            name=data.name,
            start_date=data.start_date,
            end_date=data.end_date,
            actor=get_audit_actor(admin),
        )

    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=str(exc),
        ) from exc


@router.get(
    "/billers/{biller_id}/promotions",
    response_model=list[PromotionResponse],
)
def list_promotions(
    biller_id: UUID,
    service: PromotionDependency,
):
    return service.list_promotions(biller_id)


@router.patch(
    "/promotions/{promotion_id}/disable",
    response_model=PromotionResponse,
)
def disable_promotion(
    promotion_id: UUID,
    service: PromotionDependency,
    admin: AdminDependency,
):
    try:
        return service.disable_promotion(
            promotion_id,
            actor=get_audit_actor(admin),
        )

    except ValueError as exc:
        raise HTTPException(
            status_code=404,
            detail=str(exc),
        ) from exc