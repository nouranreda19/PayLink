from decimal import Decimal
from uuid import UUID

import pytest
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.modules.biller_catalog.models import Biller, BillerService
from app.modules.biller_catalog.schemas import (
    BillerCreate,
    BillerServiceCreate,
    BillerServiceUpdate,
    BillerUpdate,
)
from app.modules.biller_catalog.service import CatalogService
from app.shared.ports.catalog_port import CatalogValidationError


@pytest.fixture
def catalog():
    engine = create_engine("sqlite:///:memory:")

    Biller.__table__.create(engine)
    BillerService.__table__.create(engine)

    with Session(engine) as db:
        yield CatalogService(db)

    engine.dispose()


@pytest.fixture
def biller(catalog):
    return catalog.create_biller(
        BillerCreate(
            code="ELECTRO_CO",
            name="ElectroCo",
            protocol="REST",
            fee_type="fixed",
            fixed_fee=Decimal("2.50"),
        )
    )


@pytest.fixture
def service(catalog, biller):
    return catalog.create_service(
        UUID(biller.id),
        BillerServiceCreate(
            code="ELECTRICITY",
            name="Electricity",
            required_fields_schema={"required": ["meter_number"]},
        ),
    )


# ==================== Biller Tests ====================


def test_create_biller(biller):
    assert biller.id is not None
    assert biller.name == "ElectroCo"
    assert biller.is_active is True
    assert biller.fixed_fee == Decimal("2.50")


def test_duplicate_biller(catalog, biller):
    with pytest.raises(ValueError, match="already exists"):
        catalog.create_biller(
            BillerCreate(
                code=biller.code,
                name="Another Company",
                protocol="REST",
                fee_type="fixed",
                fixed_fee=Decimal("3.00"),
            )
        )


def test_get_biller(catalog, biller):
    result = catalog.get_biller(UUID(biller.id))

    assert result.id == biller.id


def test_update_biller(catalog, biller):
    updated = catalog.update_biller(
        UUID(biller.id),
        BillerUpdate(
            name="Updated ElectroCo",
            fixed_fee=Decimal("3.00"),
        ),
    )

    assert updated.name == "Updated ElectroCo"
    assert updated.fixed_fee == Decimal("3.00")


def test_disable_biller(catalog, biller):
    disabled = catalog.disable_biller(UUID(biller.id))

    assert disabled.is_active is False
    assert catalog.list_billers() == []
    assert len(catalog.list_billers(active_only=False)) == 1


def test_invalid_fixed_fee(catalog):
    with pytest.raises(ValueError, match="Fixed fee is required"):
        catalog.create_biller(
            BillerCreate(
                code="INVALID",
                name="Invalid Biller",
                protocol="REST",
                fee_type="fixed",
            )
        )


# ==================== Service Tests ====================


def test_create_service(biller, service):
    assert service.id is not None
    assert service.biller_id == biller.id
    assert service.is_active is True


def test_list_services(catalog, biller, service):
    services = catalog.list_services(UUID(biller.id))

    assert len(services) == 1
    assert services[0].id == service.id


def test_update_service(catalog, service):
    updated = catalog.update_service(
        UUID(service.id),
        BillerServiceUpdate(name="Updated Electricity"),
    )

    assert updated.name == "Updated Electricity"


def test_disable_service(catalog, biller, service):
    disabled = catalog.disable_service(UUID(service.id))

    assert disabled.is_active is False
    assert catalog.list_services(UUID(biller.id)) == []


def test_create_service_for_disabled_biller(catalog, biller):
    catalog.disable_biller(UUID(biller.id))

    with pytest.raises(ValueError, match="Biller is disabled"):
        catalog.create_service(
            UUID(biller.id),
            BillerServiceCreate(
                code="NEW_SERVICE",
                name="New Service",
                required_fields_schema={},
            ),
        )


# ==================== CatalogPort Tests ====================


def test_valid_required_fields(catalog, biller, service):
    result = catalog.validate_and_get_service(
        UUID(biller.id),
        UUID(service.id),
        {"meter_number": "123456"},
    )

    assert result.biller_code == "ELECTRO_CO"
    assert result.service_code == "ELECTRICITY"
    assert result.is_active is True


def test_missing_required_field(catalog, biller, service):
    with pytest.raises(
        CatalogValidationError,
        match="Missing required field: meter_number",
    ):
        catalog.validate_and_get_service(
            UUID(biller.id),
            UUID(service.id),
            {},
        )


def test_empty_required_field(catalog, biller, service):
    with pytest.raises(
        CatalogValidationError,
        match="Missing required field: meter_number",
    ):
        catalog.validate_and_get_service(
            UUID(biller.id),
            UUID(service.id),
            {"meter_number": ""},
        )


def test_payment_to_disabled_biller(catalog, biller, service):
    catalog.disable_biller(UUID(biller.id))

    with pytest.raises(CatalogValidationError):
        catalog.validate_and_get_service(
            UUID(biller.id),
            UUID(service.id),
            {"meter_number": "123456"},
        )


def test_payment_to_disabled_service(catalog, biller, service):
    catalog.disable_service(UUID(service.id))

    with pytest.raises(CatalogValidationError):
        catalog.validate_and_get_service(
            UUID(biller.id),
            UUID(service.id),
            {"meter_number": "123456"},
        )


@pytest.mark.parametrize("invalid_value", [[], {}, 123456, True])
def test_invalid_required_field(catalog, biller, service, invalid_value):
    with pytest.raises(
        CatalogValidationError,
        match="Invalid value for field: meter_number",
    ):
        catalog.validate_and_get_service(
            UUID(biller.id),
            UUID(service.id),
            {"meter_number": invalid_value},
        )


@pytest.mark.parametrize(
    "settings",
    [
        {"fixed_fee": Decimal("-1.00")},
        {"percentage_rate": Decimal("-0.01")},
        {"percentage_rate": Decimal("1.01")},
        {"min_fee": Decimal("-1.00")},
        {"commission_rate": Decimal("-0.10")},
        {"commission_rate": Decimal("1.10")},
    ],
)
def test_invalid_fee_settings(settings):
    with pytest.raises(ValidationError):
        BillerUpdate(**settings)
