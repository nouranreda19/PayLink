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
from app.shared.ports.audit_service import AuditActor
from app.shared.ports.wallet_port import (
    HoldAlreadyFinalizedError,
    InsufficientFundsError,
    WalletError,
)

TEST_ACTOR = AuditActor(
    actor_id="test-customer",
    actor_role="CUSTOMER",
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

    adapter.credit(
        wallet_id,
        Decimal("500.00"),
        "Initial credit",
        entry_type="TOP_UP",
        actor=TEST_ACTOR,
    )
    adapter.hold(wallet_id, Decimal("150.00"), payment_ref, actor=TEST_ACTOR)

    balances = adapter.get_balances(wallet_id)

    assert balances.available == Decimal("350.00")
    assert balances.held == Decimal("150.00")


def test_capture_removes_amount_from_held(wallet_context):
    _db, adapter, wallet_id, payment_ref = wallet_context

    adapter.credit(
        wallet_id,
        Decimal("500.00"),
        "Initial credit",
        entry_type="TOP_UP",
        actor=TEST_ACTOR,
    )
    adapter.hold(wallet_id, Decimal("150.00"), payment_ref, actor=TEST_ACTOR)
    adapter.capture(wallet_id, payment_ref, actor=TEST_ACTOR)

    balances = adapter.get_balances(wallet_id)

    assert balances.available == Decimal("350.00")
    assert balances.held == Decimal("0.00")


def test_release_returns_amount_to_available(wallet_context):
    _db, adapter, wallet_id, payment_ref = wallet_context

    adapter.credit(
        wallet_id,
        Decimal("500.00"),
        "Initial credit",
        entry_type="TOP_UP",
        actor=TEST_ACTOR,
    )
    adapter.hold(wallet_id, Decimal("150.00"), payment_ref, actor=TEST_ACTOR)
    adapter.release(wallet_id, payment_ref, "Payment failed", actor=TEST_ACTOR)

    balances = adapter.get_balances(wallet_id)

    assert balances.available == Decimal("500.00")
    assert balances.held == Decimal("0.00")


def test_credit_adds_amount_to_available(wallet_context):
    _db, adapter, wallet_id, _payment_ref = wallet_context

    adapter.credit(
        wallet_id,
        Decimal("200.00"),
        "Top-up",
        entry_type="TOP_UP",
        actor=TEST_ACTOR,
    )

    balances = adapter.get_balances(wallet_id)

    assert balances.available == Decimal("200.00")
    assert balances.held == Decimal("0.00")


def test_hold_rejects_insufficient_balance(wallet_context):
    _db, adapter, wallet_id, payment_ref = wallet_context

    adapter.credit(
        wallet_id,
        Decimal("100.00"),
        "Initial credit",
        entry_type="TOP_UP",
        actor=TEST_ACTOR,
    )

    with pytest.raises(InsufficientFundsError):
        adapter.hold(wallet_id, Decimal("150.00"), payment_ref, actor=TEST_ACTOR)

    balances = adapter.get_balances(wallet_id)

    assert balances.available == Decimal("100.00")
    assert balances.held == Decimal("0.00")


def test_duplicate_hold_is_rejected(wallet_context):
    _db, adapter, wallet_id, payment_ref = wallet_context

    adapter.credit(
        wallet_id,
        Decimal("500.00"),
        "Initial credit",
        entry_type="TOP_UP",
        actor=TEST_ACTOR,
    )
    adapter.hold(wallet_id, Decimal("150.00"), payment_ref, actor=TEST_ACTOR)

    with pytest.raises(HoldAlreadyFinalizedError):
        adapter.hold(wallet_id, Decimal("150.00"), payment_ref, actor=TEST_ACTOR)

    balances = adapter.get_balances(wallet_id)

    assert balances.available == Decimal("350.00")
    assert balances.held == Decimal("150.00")


def test_ledger_entries_are_not_updated_or_deleted(wallet_context):
    db, adapter, wallet_id, payment_ref = wallet_context

    adapter.credit(
        wallet_id,
        Decimal("500.00"),
        "Initial credit",
        entry_type="TOP_UP",
        actor=TEST_ACTOR,
    )
    adapter.hold(wallet_id, Decimal("150.00"), payment_ref, actor=TEST_ACTOR)
    adapter.capture(wallet_id, payment_ref, actor=TEST_ACTOR)

    entries = db.query(LedgerEntry).filter_by(wallet_id=str(wallet_id)).all()

    actual_entries = {
        (
            entry.entry_type,
            entry.available_delta,
            entry.held_delta,
        )
        for entry in entries
    }

    expected_entries = {
        ("TOP_UP", Decimal("500.00"), Decimal("0.00")),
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
        adapter.hold(wallet_id, amount, payment_ref, actor=TEST_ACTOR)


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
        adapter.credit(
            wallet_id,
            amount,
            "Test credit",
            entry_type="TOP_UP",
            actor=TEST_ACTOR,
        )


def test_capture_rejects_already_captured_hold(wallet_context):
    _db, adapter, wallet_id, payment_ref = wallet_context

    adapter.credit(
        wallet_id,
        Decimal("500.00"),
        "Initial credit",
        entry_type="TOP_UP",
        actor=TEST_ACTOR,
    )
    adapter.hold(wallet_id, Decimal("150.00"), payment_ref, actor=TEST_ACTOR)
    adapter.capture(wallet_id, payment_ref, actor=TEST_ACTOR)

    with pytest.raises(HoldAlreadyFinalizedError):
        adapter.capture(wallet_id, payment_ref, actor=TEST_ACTOR)


def test_release_rejects_already_released_hold(wallet_context):
    _db, adapter, wallet_id, payment_ref = wallet_context

    adapter.credit(
        wallet_id,
        Decimal("500.00"),
        "Initial credit",
        entry_type="TOP_UP",
        actor=TEST_ACTOR,
    )
    adapter.hold(wallet_id, Decimal("150.00"), payment_ref, actor=TEST_ACTOR)
    adapter.release(wallet_id, payment_ref, "Payment failed", actor=TEST_ACTOR)

    with pytest.raises(HoldAlreadyFinalizedError):
        adapter.release(
            wallet_id,
            payment_ref,
            "Second release attempt",
            actor=TEST_ACTOR,
        )


def test_every_ledger_entry_has_complete_audit_log(wallet_context):
    db, adapter, wallet_id, payment_ref = wallet_context

    adapter.credit(
        wallet_id,
        Decimal("500.00"),
        "Initial credit",
        entry_type="TOP_UP",
        actor=TEST_ACTOR,
    )
    adapter.hold(wallet_id, Decimal("150.00"), payment_ref, actor=TEST_ACTOR)
    adapter.capture(wallet_id, payment_ref, actor=TEST_ACTOR)

    ledger_entries = db.query(LedgerEntry).filter_by(wallet_id=str(wallet_id)).all()

    audit_logs = db.query(AuditLog).filter_by(entity_type="LEDGER_ENTRY").all()

    audit_by_entry_id = {audit.entity_id: audit for audit in audit_logs}

    expected_actions = {
        "TOP_UP": "LEDGER_TOP_UP",
        "COMMISSION_CREDIT": "LEDGER_COMMISSION_CREDIT",
        "HOLD": "LEDGER_HOLD",
        "CAPTURE": "LEDGER_CAPTURE",
    }

    assert len(ledger_entries) == 3
    assert len(audit_logs) == 3
    assert set(audit_by_entry_id) == {entry.id for entry in ledger_entries}

    for entry in ledger_entries:
        audit = audit_by_entry_id[entry.id]

        amount = (
            abs(entry.available_delta)
            if entry.available_delta != Decimal("0.00")
            else abs(entry.held_delta)
        )

        assert audit.actor_id == "test-customer"
        assert audit.actor_role == "CUSTOMER"
        assert audit.action == expected_actions[entry.entry_type]
        assert audit.entity_type == "LEDGER_ENTRY"
        assert audit.entity_id == entry.id
        assert audit.reason == entry.reason

        assert audit.metadata_json == {
            "wallet_id": entry.wallet_id,
            "ledger_entry_type": entry.entry_type,
            "payment_id": entry.payment_id,
            "amount": str(amount),
            "executed_by": "SYSTEM",
        }

        assert audit.created_at.replace(tzinfo=UTC) == entry.created_at.replace(
            tzinfo=UTC
        )


def test_release_ledger_entry_has_complete_audit_log(wallet_context):
    db, adapter, wallet_id, payment_ref = wallet_context

    adapter.credit(
        wallet_id,
        Decimal("500.00"),
        "Initial credit",
        entry_type="TOP_UP",
        actor=TEST_ACTOR,
    )
    adapter.hold(wallet_id, Decimal("150.00"), payment_ref, actor=TEST_ACTOR)
    adapter.release(wallet_id, payment_ref, "Payment failed", actor=TEST_ACTOR)

    release_entry = (
        db.query(LedgerEntry)
        .filter_by(
            wallet_id=str(wallet_id),
            entry_type="RELEASE",
        )
        .one()
    )

    audit = (
        db.query(AuditLog)
        .filter_by(
            entity_type="LEDGER_ENTRY",
            entity_id=release_entry.id,
        )
        .one()
    )

    assert audit.actor_id == "test-customer"
    assert audit.actor_role == "CUSTOMER"
    assert audit.action == "LEDGER_RELEASE"
    assert audit.entity_id == release_entry.id
    assert audit.reason == "Payment failed"

    assert audit.metadata_json == {
        "wallet_id": release_entry.wallet_id,
        "ledger_entry_type": "RELEASE",
        "payment_id": release_entry.payment_id,
        "amount": "150.00",
        "executed_by": "SYSTEM",
    }

    assert audit.created_at.replace(tzinfo=UTC) == release_entry.created_at.replace(
        tzinfo=UTC
    )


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
            entry_type="TOP_UP",
            actor=TEST_ACTOR,
        )

    # The caller owns the transaction and must roll it back.
    db.rollback()

    entries = db.query(LedgerEntry).filter_by(wallet_id=str(wallet_id)).all()

    assert entries == []


def test_commission_credit_is_linked_to_payment_in_ledger_and_audit(
    wallet_context,
):
    db, adapter, wallet_id, payment_ref = wallet_context

    payment = db.query(Payment).filter_by(reference=payment_ref).one()

    amount = Decimal("1.00")
    reason = f"Agent commission for {payment_ref}"

    adapter.credit(
        wallet_id,
        amount,
        reason,
        payment_ref=payment_ref,
        entry_type="COMMISSION_CREDIT",
        actor=TEST_ACTOR,
    )

    ledger_entry = (
        db.query(LedgerEntry)
        .filter_by(
            wallet_id=str(wallet_id),
            entry_type="COMMISSION_CREDIT",
            payment_id=payment.id,
        )
        .one()
    )

    audit = (
        db.query(AuditLog)
        .filter_by(
            entity_type="LEDGER_ENTRY",
            entity_id=ledger_entry.id,
        )
        .one()
    )

    assert ledger_entry.payment_id == payment.id
    assert ledger_entry.entry_type == "COMMISSION_CREDIT"
    assert ledger_entry.reason == reason

    assert audit.action == "LEDGER_COMMISSION_CREDIT"
    assert audit.actor_id == "test-customer"
    assert audit.actor_role == "CUSTOMER"
    assert audit.entity_id == ledger_entry.id
    assert audit.reason == reason

    assert audit.metadata_json == {
        "wallet_id": ledger_entry.wallet_id,
        "ledger_entry_type": "COMMISSION_CREDIT",
        "payment_id": payment.id,
        "amount": "1.00",
        "executed_by": "SYSTEM",
    }
