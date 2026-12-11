
from unittest.mock import MagicMock

import pytest
from sqlalchemy.exc import IntegrityError

from app.modules.accounts_wallet.api.schemas import RegisterRequest
from app.modules.accounts_wallet.service.registration_service import (
    EmailAlreadyExistsError,
    PhoneAlreadyExistsError,
    RegistrationService,
)
from app.shared.clock import FakeClock
from app.shared.security.password import verify_password


def create_service():
    db = MagicMock()
    db.query.return_value.filter.return_value.first.return_value = None

    clock = FakeClock()

    service = RegistrationService(
        db=db,
        clock=clock,
    )

    return service, db


def test_successful_registration_creates_user_and_wallet():
    service, db = create_service()

    data = RegisterRequest(
        full_name="Nouran Reda",
        phone_number="01012345678",
        email="nouran@example.com",
        password="TestPass123!",
    )

    user, wallet = service.register(data)

    assert user.full_name == "Nouran Reda"
    assert user.phone_number == "01012345678"
    assert user.email == "nouran@example.com"

    assert user.role == "CUSTOMER"
    assert user.verification_level == "basic"
    assert user.status == "ACTIVE"

    assert user.password_hash != data.password
    assert verify_password(data.password, user.password_hash)

    assert wallet.user == user
    assert wallet.currency == "EGP"

    db.add.assert_any_call(user)
    db.add.assert_any_call(wallet)
    db.commit.assert_called_once()
    db.refresh.assert_any_call(user)
    db.refresh.assert_any_call(wallet)
    db.rollback.assert_not_called()


def test_registration_fails_when_email_already_exists():
    service, db = create_service()

    existing_user = MagicMock()
    existing_user.email = "nouran@example.com"
    existing_user.phone_number = "01099999999"

    db.query.return_value.filter.return_value.first.return_value = (
        existing_user
    )

    data = RegisterRequest(
        full_name="Another User",
        phone_number="01012345678",
        email="nouran@example.com",
        password="TestPass123!",
    )

    with pytest.raises(EmailAlreadyExistsError):
        service.register(data)

    db.add.assert_not_called()
    db.commit.assert_not_called()
    db.rollback.assert_not_called()


def test_registration_fails_when_phone_number_already_exists():
    service, db = create_service()

    existing_user = MagicMock()
    existing_user.email = "another@example.com"
    existing_user.phone_number = "01012345678"

    db.query.return_value.filter.return_value.first.return_value = (
        existing_user
    )

    data = RegisterRequest(
        full_name="Another User",
        phone_number="01012345678",
        email="nouran@example.com",
        password="TestPass123!",
    )

    with pytest.raises(PhoneAlreadyExistsError):
        service.register(data)

    db.add.assert_not_called()
    db.commit.assert_not_called()
    db.rollback.assert_not_called()


def test_registration_rolls_back_when_database_error_occurs():
    service, db = create_service()

    db.commit.side_effect = RuntimeError("Database failure")

    data = RegisterRequest(
        full_name="Another User",
        phone_number="01012345678",
        email="nouran@example.com",
        password="TestPass123!",
    )

    with pytest.raises(RuntimeError, match="Database failure"):
        service.register(data)

    assert db.add.call_count == 2
    db.commit.assert_called_once()
    db.rollback.assert_called_once()
    db.refresh.assert_not_called()


def test_registration_handles_duplicate_email_race_condition():
    service, db = create_service()

    existing_user = MagicMock()
    existing_user.email = "nouran@example.com"
    existing_user.phone_number = "01099999999"

    first_result = (
        db.query.return_value.filter.return_value.first
    )
    first_result.side_effect = [None, existing_user]

    db.commit.side_effect = IntegrityError(
        "INSERT",
        {},
        Exception("Duplicate email"),
    )

    data = RegisterRequest(
        full_name="Another User",
        phone_number="01012345678",
        email="nouran@example.com",
        password="TestPass123!",
    )

    with pytest.raises(EmailAlreadyExistsError):
        service.register(data)

    assert db.add.call_count == 2
    db.commit.assert_called_once()
    db.rollback.assert_called_once()
    assert first_result.call_count == 2
    db.refresh.assert_not_called()


def test_registration_handles_duplicate_phone_race_condition():
    service, db = create_service()

    existing_user = MagicMock()
    existing_user.email = "another@example.com"
    existing_user.phone_number = "01012345678"

    first_result = (
        db.query.return_value.filter.return_value.first
    )
    first_result.side_effect = [None, existing_user]

    db.commit.side_effect = IntegrityError(
        "INSERT",
        {},
        Exception("Duplicate phone number"),
    )

    data = RegisterRequest(
        full_name="Another User",
        phone_number="01012345678",
        email="nouran@example.com",
        password="TestPass123!",
    )

    with pytest.raises(PhoneAlreadyExistsError):
        service.register(data)

    assert db.add.call_count == 2
    db.commit.assert_called_once()
    db.rollback.assert_called_once()
    assert first_result.call_count == 2
    db.refresh.assert_not_called()
