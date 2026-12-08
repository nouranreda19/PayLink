
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.modules.accounts_wallet.domain.models import Wallet
from app.modules.accounts_wallet.service.wallet_service import WalletService
from app.shared.database import Base
from app.shared.ports.wallet_port import (
    HoldAlreadyFinalizedError,
    InsufficientFundsError,
    WalletError,
    WalletNotFoundError,
)


@pytest.fixture
def db():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    Base.metadata.create_all(bind=engine)

    TestingSession = sessionmaker(
        autocommit=False,
        autoflush=False,
        bind=engine,
    )

    session = TestingSession()

    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


@pytest.fixture
def wallet_setup(db):
    wallet_id = uuid4()

    wallet = Wallet(
        id=str(wallet_id),
        available_balance=Decimal("1000.00"),
        held_balance=Decimal("0.00"),
    )

    db.add(wallet)
    db.flush()

    service = WalletService(db)

    return service, wallet_id


def test_hold_reserves_money(wallet_setup):
    service, wallet_id = wallet_setup

    service.hold(wallet_id, Decimal("200.00"), "PAY-001")

    balances = service.get_balances(wallet_id)

    assert balances.available == Decimal("800.00")
    assert balances.held == Decimal("200.00")


def test_capture_deducts_held_money(wallet_setup):
    service, wallet_id = wallet_setup

    service.hold(wallet_id, Decimal("200.00"), "PAY-002")
    service.capture(wallet_id, "PAY-002")

    balances = service.get_balances(wallet_id)

    assert balances.available == Decimal("800.00")
    assert balances.held == Decimal("0.00")


def test_release_returns_money(wallet_setup):
    service, wallet_id = wallet_setup

    service.hold(wallet_id, Decimal("200.00"), "PAY-003")
    service.release(wallet_id, "PAY-003", "Biller refused")

    balances = service.get_balances(wallet_id)

    assert balances.available == Decimal("1000.00")
    assert balances.held == Decimal("0.00")


def test_hold_rejects_insufficient_funds(wallet_setup):
    service, wallet_id = wallet_setup

    with pytest.raises(InsufficientFundsError):
        service.hold(wallet_id, Decimal("1500.00"), "PAY-004")

    balances = service.get_balances(wallet_id)

    assert balances.available == Decimal("1000.00")
    assert balances.held == Decimal("0.00")


def test_cannot_capture_same_hold_twice(wallet_setup):
    service, wallet_id = wallet_setup

    service.hold(wallet_id, Decimal("200.00"), "PAY-005")
    service.capture(wallet_id, "PAY-005")

    with pytest.raises(HoldAlreadyFinalizedError):
        service.capture(wallet_id, "PAY-005")


def test_cannot_release_same_hold_twice(wallet_setup):
    service, wallet_id = wallet_setup

    service.hold(wallet_id, Decimal("200.00"), "PAY-006")
    service.release(wallet_id, "PAY-006", "Payment refused")

    with pytest.raises(HoldAlreadyFinalizedError):
        service.release(wallet_id, "PAY-006", "Duplicate release")


def test_wallet_not_found(wallet_setup):
    service, _ = wallet_setup

    with pytest.raises(WalletNotFoundError):
        service.get_balances(uuid4())


def test_credit_adds_money(wallet_setup):
    service, wallet_id = wallet_setup

    service.credit(wallet_id, Decimal("500.00"), "Wallet funding")

    balances = service.get_balances(wallet_id)

    assert balances.available == Decimal("1500.00")
    assert balances.held == Decimal("0.00")


def test_failed_capture_rolls_back_hold_and_wallet_changes(
    wallet_setup,
    db,
    monkeypatch,
):
    service, wallet_id = wallet_setup

    # First, create a hold and commit it.
    service.hold(wallet_id, Decimal("200.00"), "PAY-009")
    db.commit()

    # Simulate failure when updating the wallet's held balance.
    monkeypatch.setattr(
        service.repository,
        "settle_held_funds",
        lambda **kwargs: False,
    )

    # Capture should fail.
    with pytest.raises(WalletError):
        service.capture(wallet_id, "PAY-009")

    # Roll back the failed capture transaction.
    db.rollback()

    # The hold must still be ACTIVE.
    hold = service.repository.get_hold("PAY-009")
    assert hold is not None
    assert hold.status == "ACTIVE"

    # The wallet balances must remain unchanged.
    balances = service.get_balances(wallet_id)

    assert balances.available == Decimal("800.00")
    assert balances.held == Decimal("200.00")
