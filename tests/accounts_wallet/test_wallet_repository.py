
from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.modules.biller_catalog.models
import app.modules.payments.models  # noqa: F401
from app.modules.accounts_wallet.domain.ledger import (
    LedgerEntry as DomainLedgerEntry,
)
from app.modules.accounts_wallet.domain.ledger import (
    calculate_balances,
)
from app.modules.accounts_wallet.models import LedgerEntry, User, Wallet
from app.shared.database import Base


@pytest.fixture
def db_session():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)

    Session = sessionmaker(bind=engine)
    session = Session()

    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def test_wallet_balance_is_calculated_from_ledger_entries(db_session):
    now = datetime.now(UTC)

    user = User(
        id=str(uuid4()),
        full_name="Test User",
        phone_number="01000000000",
        email="test@example.com",
        password_hash="test-password-hash",
        role="customer",
        verification_level="basic",
        status="active",
        created_at=now,
    )

    wallet = Wallet(
        id=str(uuid4()),
        user=user,
        currency="EGP",
        created_at=now,
    )

    db_session.add(user)
    db_session.add(wallet)
    db_session.flush()

    db_session.add_all(
        [
            LedgerEntry(
                wallet_id=wallet.id,
                entry_type="CREDIT",
                available_delta=Decimal("500.00"),
                held_delta=Decimal("0.00"),
                reason="Initial credit",
                created_at=now,
            ),
            LedgerEntry(
                wallet_id=wallet.id,
                entry_type="HOLD",
                available_delta=Decimal("-100.00"),
                held_delta=Decimal("100.00"),
                reason="Payment hold",
                created_at=now,
            ),
        ]
    )

    db_session.flush()

    entries = db_session.query(LedgerEntry).filter_by(
        wallet_id=wallet.id
    ).all()

    domain_entries = [
        DomainLedgerEntry(
            available_delta=entry.available_delta,
            held_delta=entry.held_delta,
        )
        for entry in entries
    ]

    balances = calculate_balances(domain_entries)

    assert balances.available == Decimal("400.00")
    assert balances.held == Decimal("100.00")


def test_wallet_balance_sums_all_ledger_entries(db_session):
    entries = [
        DomainLedgerEntry(
            available_delta=Decimal("500.00"),
            held_delta=Decimal("0.00"),
        ),
        DomainLedgerEntry(
            available_delta=Decimal("-100.00"),
            held_delta=Decimal("100.00"),
        ),
        DomainLedgerEntry(
            available_delta=Decimal("50.00"),
            held_delta=Decimal("-50.00"),
        ),
    ]

    balances = calculate_balances(entries)

    assert balances.available == Decimal("450.00")
    assert balances.held == Decimal("50.00")
