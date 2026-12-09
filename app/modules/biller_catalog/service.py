from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from app.modules.biller_catalog.models import Biller, BillerService
from app.modules.biller_catalog.schemas import (
    BillerCreate,
    BillerServiceCreate,
    BillerServiceUpdate,
    BillerUpdate,
)
from app.shared.ports.catalog_port import (
    BillerServiceInfo,
    CatalogPort,
    CatalogValidationError,
)


class CatalogService(CatalogPort):
    def __init__(self, db: Session):
        self.db = db

    # ==================== Billers ====================

    def create_biller(self, data: BillerCreate) -> Biller:
        existing = (
            self.db.query(Biller)
            .filter(Biller.code == data.code)
            .first()
        )

        if existing is not None:
            raise ValueError("Biller code already exists")

        biller = Biller(
            **data.model_dump(),
            is_active=True,
        )

        self.validate_fee_settings(biller)

        self.db.add(biller)
        self.db.commit()
        self.db.refresh(biller)

        return biller

    def get_biller(self, biller_id: UUID) -> Biller:
        biller = self.db.get(Biller, str(biller_id))

        if biller is None:
            raise ValueError("Biller not found")

        return biller

    def list_billers(
        self,
        active_only: bool = True,
    ) -> list[Biller]:
        query = self.db.query(Biller)

        if active_only:
            query = query.filter(Biller.is_active.is_(True))

        return query.order_by(Biller.name).all()

    def update_biller(
        self,
        biller_id: UUID,
        data: BillerUpdate,
    ) -> Biller:
        biller = self.get_biller(biller_id)

        changes = data.model_dump(exclude_unset=True)

        for field in ("name", "protocol", "fee_type", "commission_rate"):
            if field in changes and changes[field] is None:
                raise ValueError(f"{field} cannot be null")

        try:
            for field, value in changes.items():
                setattr(biller, field, value)

            self.validate_fee_settings(biller)

            self.db.commit()

        except Exception:
            self.db.rollback()
            raise

        self.db.refresh(biller)

        return biller

    def disable_biller(self, biller_id: UUID) -> Biller:
        biller = self.get_biller(biller_id)

        biller.is_active = False

        self.db.commit()
        self.db.refresh(biller)

        return biller

    # ==================== Services ====================

    def create_service(
        self,
        biller_id: UUID,
        data: BillerServiceCreate,
    ) -> BillerService:
        biller = self.get_biller(biller_id)

        if not biller.is_active:
            raise ValueError("Biller is disabled")

        existing = (
            self.db.query(BillerService)
            .filter(
                BillerService.biller_id == biller.id,
                BillerService.code == data.code,
            )
            .first()
        )

        if existing is not None:
            raise ValueError("Service code already exists")

        service = BillerService(
            biller_id=biller.id,
            **data.model_dump(),
            is_active=True,
        )

        self.db.add(service)
        self.db.commit()
        self.db.refresh(service)

        return service

    def get_service(self, service_id: UUID) -> BillerService:
        service = self.db.get(BillerService, str(service_id))

        if service is None:
            raise ValueError("Service not found")

        return service

    def list_services(
        self,
        biller_id: UUID,
        active_only: bool = True,
    ) -> list[BillerService]:
        biller = self.get_biller(biller_id)

        if active_only and not biller.is_active:
            return []

        query = self.db.query(BillerService).filter(
            BillerService.biller_id == biller.id
        )

        if active_only:
            query = query.filter(
                BillerService.is_active.is_(True)
            )

        return query.order_by(BillerService.name).all()

    def update_service(
        self,
        service_id: UUID,
        data: BillerServiceUpdate,
    ) -> BillerService:
        service = self.get_service(service_id)

        changes = data.model_dump(exclude_unset=True)

        for field, value in changes.items():
            if value is None:
                raise ValueError(f"{field} cannot be null")

        for field, value in changes.items():
            setattr(service, field, value)

        self.db.commit()
        self.db.refresh(service)

        return service

    def disable_service(
        self,
        service_id: UUID,
    ) -> BillerService:
        service = self.get_service(service_id)

        service.is_active = False

        self.db.commit()
        self.db.refresh(service)

        return service

    # ==================== Validation ====================

    def validate_fee_settings(self, biller: Biller) -> None:
        if biller.fee_type == "fixed":
            if biller.fixed_fee is None:
                raise ValueError("Fixed fee is required")

        elif biller.fee_type == "percentage":
            if biller.percentage_rate is None:
                raise ValueError("Percentage rate is required")

            if biller.min_fee is None:
                raise ValueError("Minimum fee is required")

        elif biller.fee_type != "tiered":
            raise ValueError("Unsupported fee type")

    # ==================== CatalogPort ====================

    def validate_and_get_service(
        self,
        biller_id: UUID,
        service_id: UUID,
        input_fields: dict[str, Any],
    ) -> BillerServiceInfo:
        biller = self.db.get(Biller, str(biller_id))

        if biller is None or not biller.is_active:
            raise CatalogValidationError(
                "Biller is not available"
            )

        service = self.db.get(BillerService, str(service_id))

        if (
            service is None
            or not service.is_active
            or service.biller_id != biller.id
        ):
            raise CatalogValidationError(
                "Service is not available"
            )

        required_fields = service.required_fields_schema.get(
            "required", []
        )

        for field in required_fields:
            value = input_fields.get(field)

            if value is None or (
                isinstance(value, str) and not value.strip()
            ):
                raise CatalogValidationError(
                    f"Missing required field: {field}"
                )

        return BillerServiceInfo(
            biller_id=UUID(biller.id),
            biller_code=biller.code,
            service_id=UUID(service.id),
            service_code=service.code,
            is_active=True,
        )