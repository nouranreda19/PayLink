from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.modules.biller_catalog.schemas import (
    BillerCreate,
    BillerResponse,
    BillerServiceCreate,
    BillerServiceResponse,
    BillerServiceUpdate,
    BillerUpdate,
)
from app.modules.biller_catalog.service import CatalogService
from app.shared.database import get_db

router = APIRouter(
    prefix="/api/v1/catalog",
    tags=["catalog"],
)


def get_catalog_service(
    db: Annotated[Session, Depends(get_db)],
) -> CatalogService:
    return CatalogService(db)


CatalogDependency = Annotated[
    CatalogService,
    Depends(get_catalog_service),
]


# ==================== Billers ====================


@router.post(
    "/billers",
    response_model=BillerResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_biller(
    data: BillerCreate,
    service: CatalogDependency,
):
    try:
        return service.create_biller(data)

    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=str(exc),
        ) from exc


@router.get(
    "/billers",
    response_model=list[BillerResponse],
)
def list_billers(
    service: CatalogDependency,
):
    return service.list_billers(active_only=True)


@router.get(
    "/billers/{biller_id}",
    response_model=BillerResponse,
)
def get_biller(
    biller_id: UUID,
    service: CatalogDependency,
):
    try:
        biller = service.get_biller(biller_id)

        if not biller.is_active:
            raise ValueError("Biller not found")

        return biller

    except ValueError as exc:
        raise HTTPException(
            status_code=404,
            detail=str(exc),
        ) from exc


@router.patch(
    "/billers/{biller_id}",
    response_model=BillerResponse,
)
def update_biller(
    biller_id: UUID,
    data: BillerUpdate,
    service: CatalogDependency,
):
    try:
        return service.update_biller(biller_id, data)

    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=str(exc),
        ) from exc


@router.patch(
    "/billers/{biller_id}/disable",
    response_model=BillerResponse,
)
def disable_biller(
    biller_id: UUID,
    service: CatalogDependency,
):
    try:
        return service.disable_biller(biller_id)

    except ValueError as exc:
        raise HTTPException(
            status_code=404,
            detail=str(exc),
        ) from exc


# ==================== Services ====================


@router.post(
    "/billers/{biller_id}/services",
    response_model=BillerServiceResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_service(
    biller_id: UUID,
    data: BillerServiceCreate,
    service: CatalogDependency,
):
    try:
        return service.create_service(biller_id, data)

    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=str(exc),
        ) from exc


@router.get(
    "/billers/{biller_id}/services",
    response_model=list[BillerServiceResponse],
)
def list_services(
    biller_id: UUID,
    service: CatalogDependency,
):
    try:
        return service.list_services(
            biller_id,
            active_only=True,
        )

    except ValueError as exc:
        raise HTTPException(
            status_code=404,
            detail=str(exc),
        ) from exc


@router.get(
    "/services/{service_id}",
    response_model=BillerServiceResponse,
)
def get_service(
    service_id: UUID,
    service: CatalogDependency,
):
    try:
        item = service.get_service(service_id)
        biller = service.get_biller(UUID(item.biller_id))

        if not item.is_active or not biller.is_active:
            raise ValueError("Service not found")

        return item

    except ValueError as exc:
        raise HTTPException(
            status_code=404,
            detail=str(exc),
        ) from exc


@router.patch(
    "/services/{service_id}",
    response_model=BillerServiceResponse,
)
def update_service(
    service_id: UUID,
    data: BillerServiceUpdate,
    service: CatalogDependency,
):
    try:
        return service.update_service(service_id, data)

    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=str(exc),
        ) from exc


@router.patch(
    "/services/{service_id}/disable",
    response_model=BillerServiceResponse,
)
def disable_service(
    service_id: UUID,
    service: CatalogDependency,
):
    try:
        return service.disable_service(service_id)

    except ValueError as exc:
        raise HTTPException(
            status_code=404,
            detail=str(exc),
        ) from exc