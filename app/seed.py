import argparse
from decimal import Decimal
from uuid import UUID

from sqlalchemy.orm import Session

from app.modules.biller_catalog.models import Biller, BillerService
from app.modules.biller_catalog.schemas import (
    BillerCreate,
    BillerServiceCreate,
)
from app.modules.biller_catalog.service import CatalogService
from app.shared.config_service import ConfigService
from app.shared.database import SessionLocal


def seed_biller(
    db: Session,
    biller_data: BillerCreate,
    service_data: BillerServiceCreate,
) -> None:
    catalog = CatalogService(db)

    biller = db.query(Biller).filter(Biller.code == biller_data.code).one_or_none()

    if biller is None:
        biller = catalog.create_biller(biller_data)

    if not biller.is_active:
        return

    service = (
        db.query(BillerService)
        .filter(
            BillerService.biller_id == biller.id,
            BillerService.code == service_data.code,
        )
        .one_or_none()
    )

    if service is None:
        catalog.create_service(
            UUID(biller.id),
            service_data,
        )


def seed_data(
    db: Session,
    idempotency_retention_hours: int,
) -> None:
    config_service = ConfigService(db)

    config_service.initialize_config(idempotency_retention_hours)

    # ElectroCo
    seed_biller(
        db,
        BillerCreate(
            code="ELECTRO_CO",
            name="ElectroCo",
            protocol="REST",
            fee_type="fixed",
            fixed_fee=Decimal("2.50"),
            commission_rate=Decimal("0.40"),
        ),
        BillerServiceCreate(
            code="ELECTRICITY",
            name="Electricity",
            required_fields_schema={"required": ["meter_number"]},
        ),
    )

    # AquaCo
    seed_biller(
        db,
        BillerCreate(
            code="AQUA_CO",
            name="AquaCo",
            protocol="SOAP",
            fee_type="fixed",
            fixed_fee=Decimal("2.50"),
            commission_rate=Decimal("0.40"),
        ),
        BillerServiceCreate(
            code="WATER",
            name="Water",
            required_fields_schema={"required": ["account_number"]},
        ),
    )

    # TopUpNet
    seed_biller(
        db,
        BillerCreate(
            code="TOPUP_NET",
            name="TopUpNet",
            protocol="REST",
            fee_type="percentage",
            percentage_rate=Decimal("0.015"),
            min_fee=Decimal("1.00"),
            commission_rate=Decimal("0.40"),
        ),
        BillerServiceCreate(
            code="MOBILE_TOPUP",
            name="Mobile Top-Up",
            required_fields_schema={"required": ["phone_number"]},
        ),
    )


def main() -> None:
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--idempotency-retention-hours",
        type=int,
        required=True,
    )

    args = parser.parse_args()

    if args.idempotency_retention_hours <= 0:
        parser.error("Retention hours must be positive")

    with SessionLocal() as db:
        seed_data(
            db,
            args.idempotency_retention_hours,
        )

    print("Seed data initialized successfully")


if __name__ == "__main__":
    main()
