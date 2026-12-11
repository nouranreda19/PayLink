
from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.modules.accounts_wallet.models
import app.modules.biller_catalog.models  # noqa: F401
from app.modules.accounts_wallet.models import LedgerEntry, User, Wallet
from app.modules.accounts_wallet.repo.wallet_adapter import WalletAdapter
from app.modules.audit.models import AuditLog
from app.modules.payments.models import Payment
from app.shared.clock import FakeClock
from app.shared.database import Base
from app.shared.ports.wallet_port import (
    HoldAlreadyFinalizedError,
    InsufficientFundsError,
    WalletError,
)


@pytest.fixture
def wallet_context():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)

    Session = sessionmaker(bind=engine)
    db = Session()

    now = datetime.now(UTC)

    user_id = str(uuid4())
    wallet_id = uuid4()
    payment_id = str(uuid4())
    payment_ref = "PAY-TEST-001"

    user = User(
        id=user_id,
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
        id=str(wallet_id),
        user_id=user_id,
        currency="EGP",
        created_at=now,
    )

    payment = Payment(
        id=payment_id,
        reference=payment_ref,
        idempotency_key="idem-wallet-test-001",
        request_hash="test-request-hash",
        customer_id=user_id,
        biller_id="biller-1",
        service_id="service-1",
        customer_inputs={},
        bill_amount=Decimal("100.00"),
        service_fee=Decimal("5.00"),
        total_amount=Decimal("105.00"),
        agent_commission=Decimal("0.00"),
        state="Initiated",
        retry_count=0,
        created_at=now,
        updated_at=now,
    )

    db.add_all([user, wallet, payment])
    db.flush()

    adapter = WalletAdapter(db, FakeClock(now))

    yield db, adapter, wallet_id, payment_ref

    db.close()
    engine.dispose()


def test_hold_moves_amount_from_available_to_held(wallet_context):
    _db, adapter, wallet_id, payment_ref = wallet_context

    adapter.credit(wallet_id, Decimal("500.00"), "Initial credit")
    adapter.hold(wallet_id, Decimal("150.00"), payment_ref)

    balances = adapter.get_balances(wallet_id)

    assert balances.available == Decimal("350.00")
    assert balances.held == Decimal("150.00")


def test_capture_removes_amount_from_held(wallet_context):
    _db, adapter, wallet_id, payment_ref = wallet_context

    adapter.credit(wallet_id, Decimal("500.00"), "Initial credit")
    adapter.hold(wallet_id, Decimal("150.00"), payment_ref)
    adapter.capture(wallet_id, payment_ref)

    balances = adapter.get_balances(wallet_id)

    assert balances.available == Decimal("350.00")
    assert balances.held == Decimal("0.00")


def test_release_returns_amount_to_available(wallet_context):
    _db, adapter, wallet_id, payment_ref = wallet_context

    adapter.credit(wallet_id, Decimal("500.00"), "Initial credit")
    adapter.hold(wallet_id, Decimal("150.00"), payment_ref)
    adapter.release(wallet_id, payment_ref, "Payment failed")

    balances = adapter.get_balances(wallet_id)

    assert balances.available == Decimal("500.00")
    assert balances.held == Decimal("0.00")


def test_credit_adds_amount_to_available(wallet_context):
    _db, adapter, wallet_id, _payment_ref = wallet_context

    adapter.credit(wallet_id, Decimal("200.00"), "Top-up")

    balances = adapter.get_balances(wallet_id)

    assert balances.available == Decimal("200.00")
    assert balances.held == Decimal("0.00")


def test_hold_rejects_insufficient_balance(wallet_context):
    _db, adapter, wallet_id, payment_ref = wallet_context

    adapter.credit(wallet_id, Decimal("100.00"), "Initial credit")

    with pytest.raises(InsufficientFundsError):
        adapter.hold(wallet_id, Decimal("150.00"), payment_ref)

    balances = adapter.get_balances(wallet_id)

    assert balances.available == Decimal("100.00")
    assert balances.held == Decimal("0.00")


def test_duplicate_hold_is_rejected(wallet_context):
    _db, adapter, wallet_id, payment_ref = wallet_context

    adapter.credit(wallet_id, Decimal("500.00"), "Initial credit")
    adapter.hold(wallet_id, Decimal("150.00"), payment_ref)

    with pytest.raises(HoldAlreadyFinalizedError):
        adapter.hold(wallet_id, Decimal("150.00"), payment_ref)

    balances = adapter.get_balances(wallet_id)

    assert balances.available == Decimal("350.00")
    assert balances.held == Decimal("150.00")


def test_ledger_entries_are_not_updated_or_deleted(wallet_context):
    db, adapter, wallet_id, payment_ref = wallet_context

    adapter.credit(wallet_id, Decimal("500.00"), "Initial credit")
    adapter.hold(wallet_id, Decimal("150.00"), payment_ref)
    adapter.capture(wallet_id, payment_ref)

    entries = (
        db.query(LedgerEntry)
        .filter_by(wallet_id=str(wallet_id))
        .all()
    )

    actual_entries = {
        (
            entry.entry_type,
            entry.available_delta,
            entry.held_delta,
        )
        for entry in entries
    }

    expected_entries = {
        ("CREDIT", Decimal("500.00"), Decimal("0.00")),
        ("HOLD", Decimal("-150.00"), Decimal("150.00")),
        ("CAPTURE", Decimal("0.00"), Decimal("-150.00")),
    }

    assert len(entries) == 3
    assert actual_entries == expected_entries


@pytest.mark.parametrize(
    "amount",
    [
        Decimal("0.00"),
        Decimal("-10.00"),
        Decimal("NaN"),
        Decimal("Infinity"),
    ],
)
def test_hold_rejects_invalid_amounts(wallet_context, amount):
    _db, adapter, wallet_id, payment_ref = wallet_context

    with pytest.raises(WalletError):
        adapter.hold(wallet_id, amount, payment_ref)


@pytest.mark.parametrize(
    "amount",
    [
        Decimal("0.00"),
        Decimal("-10.00"),
        Decimal("NaN"),
        Decimal("Infinity"),
    ],
)
def test_credit_rejects_invalid_amounts(wallet_context, amount):
    _db, adapter, wallet_id, _payment_ref = wallet_context

    with pytest.raises(WalletError):
        adapter.credit(wallet_id, amount, "Test credit")


def test_capture_rejects_already_captured_hold(wallet_context):
    _db, adapter, wallet_id, payment_ref = wallet_context

    adapter.credit(wallet_id, Decimal("500.00"), "Initial credit")
    adapter.hold(wallet_id, Decimal("150.00"), payment_ref)
    adapter.capture(wallet_id, payment_ref)

    with pytest.raises(HoldAlreadyFinalizedError):
        adapter.capture(wallet_id, payment_ref)



def test_release_rejects_already_released_hold(wallet_context):
    _db, adapter, wallet_id, payment_ref = wallet_context

    adapter.credit(wallet_id, Decimal("500.00"), "Initial credit")
    adapter.hold(wallet_id, Decimal("150.00"), payment_ref)
    adapter.release(wallet_id, payment_ref, "Payment failed")

    with pytest.raises(HoldAlreadyFinalizedError):
        adapter.release(
            wallet_id,
            payment_ref,
            "Second release attempt",
        )

def test_every_ledger_entry_has_audit_log(wallet_context):
    db, adapter, wallet_id, payment_ref = wallet_context

    adapter.credit(wallet_id, Decimal("500.00"), "Initial credit")
    adapter.hold(wallet_id, Decimal("150.00"), payment_ref)
    adapter.capture(wallet_id, payment_ref)

    ledger_entries = (
        db.query(LedgerEntry)
        .filter_by(wallet_id=str(wallet_id))
        .all()
    )

    audit_logs = (
        db.query(AuditLog)
        .filter_by(entity_type="LEDGER_ENTRY")
        .all()
    )

    audited_entry_ids = {
        audit.entity_id
        for audit in audit_logs
    }

    ledger_entry_ids = {
        entry.id
        for entry in ledger_entries
    }

    assert len(ledger_entries) == 3
    assert ledger_entry_ids.issubset(audited_entry_ids)

def test_ledger_entry_is_rolled_back_when_audit_fails(wallet_context):
    db, adapter, wallet_id, _payment_ref = wallet_context

    def fail_audit(*args, **kwargs):
        raise RuntimeError("Audit service unavailable")

    adapter.audit_service.record = fail_audit

    with pytest.raises(RuntimeError, match="Audit service unavailable"):
        adapter.credit(
            wallet_id,
            Decimal("200.00"),
            "Test credit",
        )

    # The caller owns the transaction and must roll it back.
    db.rollback()

    entries = (
        db.query(LedgerEntry)
        .filter_by(wallet_id=str(wallet_id))
        .all()
    )

    assert entries == []
