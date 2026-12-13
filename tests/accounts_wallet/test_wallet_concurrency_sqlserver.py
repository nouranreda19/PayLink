import threading
import time
from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.orm import sessionmaker

from app.modules.accounts_wallet.models import User, Wallet
from app.modules.accounts_wallet.repo.wallet_adapter import WalletAdapter
from app.modules.biller_catalog.models import Biller, BillerService
from app.modules.payments.models import Payment
from app.shared.clock import FakeClock
from app.shared.database import Base, engine
from app.shared.ports.audit_service import AuditActor
from app.shared.ports.wallet_port import InsufficientFundsError

EXPECTED_DATABASE = "PayLink_WalletConcurrencyTest"


def test_two_concurrent_holds_cannot_overdraw_wallet():
    # Never run this test against the project database.
    if engine.url.database != EXPECTED_DATABASE:
        pytest.skip(
            f"Requires dedicated database {EXPECTED_DATABASE}; "
            f"configured database is {engine.url.database!r}."
        )

    with engine.connect() as connection:
        actual_database = connection.execute(text("SELECT DB_NAME()")).scalar_one()

    if actual_database != EXPECTED_DATABASE:
        pytest.skip(
            f"Connected to {actual_database!r} instead of {EXPECTED_DATABASE!r}."
        )

    Base.metadata.create_all(bind=engine)

    SessionLocal = sessionmaker(
        bind=engine,
        autoflush=False,
        expire_on_commit=False,
    )

    now = datetime.now(UTC)

    user_id = str(uuid4())
    actor = AuditActor(actor_id=user_id, actor_role="CUSTOMER")
    wallet_id = uuid4()
    biller_id = str(uuid4())
    service_id = str(uuid4())

    payment_refs = [
        f"PAY-CONCURRENCY-{uuid4().hex}",
        f"PAY-CONCURRENCY-{uuid4().hex}",
    ]

    # Prepare independent test records.
    setup_db = SessionLocal()

    try:
        user = User(
            id=user_id,
            full_name="Concurrency Test User",
            phone_number=f"01{uuid4().int % 10**9:09d}",
            email=f"{uuid4().hex}@example.com",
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

        biller = Biller(
            id=biller_id,
            code=f"TEST-{uuid4().hex[:12]}",
            name="Concurrency Test Biller",
            protocol="MOCK",
            is_active=True,
            fee_type="FIXED",
            fixed_fee=Decimal("0.00"),
            commission_rate=Decimal("0.0000"),
        )

        service = BillerService(
            id=service_id,
            biller_id=biller_id,
            code="TEST-SERVICE",
            name="Concurrency Test Service",
            required_fields_schema={},
            is_active=True,
        )

        payments = [
            Payment(
                id=str(uuid4()),
                reference=payment_ref,
                idempotency_key=f"IDEM-{uuid4().hex}",
                request_hash="test-request-hash",
                customer_id=user_id,
                biller_id=biller_id,
                service_id=service_id,
                customer_inputs={},
                bill_amount=Decimal("80.00"),
                service_fee=Decimal("0.00"),
                total_amount=Decimal("80.00"),
                agent_commission=Decimal("0.00"),
                state="Initiated",
                retry_count=0,
                created_at=now,
                updated_at=now,
            )
            for payment_ref in payment_refs
        ]

        # Insert parent records first.
        setup_db.add_all([user, wallet, biller])
        setup_db.flush()

        # Insert the service after its biller exists.
        setup_db.add(service)
        setup_db.flush()

        # Insert payments after their referenced records exist.
        setup_db.add_all(payments)
        setup_db.flush()

        initial_adapter = WalletAdapter(
            setup_db,
            FakeClock(now),
        )

        initial_adapter.credit(
            wallet_id,
            Decimal("100.00"),
            "Initial concurrency test credit",
            entry_type="TOP_UP",
            actor=actor,
        )

        setup_db.commit()

    except Exception:
        setup_db.rollback()
        raise

    finally:
        setup_db.close()

    first_hold_done = threading.Event()
    allow_first_commit = threading.Event()
    second_started = threading.Event()

    outcomes = []
    errors = []
    session_ids = {}

    def first_payment():
        db = SessionLocal()

        try:
            session_ids["first"] = db.execute(text("SELECT @@SPID")).scalar_one()

            adapter = WalletAdapter(db, FakeClock(now))

            adapter.hold(
                wallet_id,
                Decimal("80.00"),
                payment_refs[0],
                actor=actor,
            )

            first_hold_done.set()

            if not allow_first_commit.wait(timeout=15):
                raise TimeoutError("First transaction was not released")

            db.commit()
            outcomes.append("first_success")

        except Exception as exc:  # noqa: BLE001
            db.rollback()
            errors.append(("first", repr(exc)))

        finally:
            db.close()

    def second_payment():
        db = SessionLocal()

        try:
            session_ids["second"] = db.execute(text("SELECT @@SPID")).scalar_one()

            adapter = WalletAdapter(db, FakeClock(now))

            original_get_wallet = adapter.repository.get_wallet_for_update

            def signal_before_lock(requested_wallet_id):
                second_started.set()
                return original_get_wallet(requested_wallet_id)

            adapter.repository.get_wallet_for_update = signal_before_lock

            adapter.hold(
                wallet_id,
                Decimal("80.00"),
                payment_refs[1],
                actor=actor,
            )

            db.commit()
            outcomes.append("second_success")

        except InsufficientFundsError:
            db.rollback()
            outcomes.append("second_rejected")

        except Exception as exc:  # noqa: BLE001
            db.rollback()
            errors.append(("second", repr(exc)))

        finally:
            db.close()

    first_thread = threading.Thread(target=first_payment)
    second_thread = threading.Thread(target=second_payment)

    try:
        first_thread.start()

        assert first_hold_done.wait(timeout=10), (
            "First transaction did not complete its HOLD"
        )

        second_thread.start()

        assert second_started.wait(timeout=10), (
            "Second transaction did not reach the wallet lock query"
        )

        # Wait until SQL Server confirms that the second session
        # is blocked by the first session on a lock.
        lock_wait = None
        deadline = time.monotonic() + 10

        while time.monotonic() < deadline:
            with engine.connect() as monitor_db:
                lock_wait = (
                    monitor_db.execute(
                        text("""
                        SELECT wait_type, blocking_session_id
                        FROM sys.dm_exec_requests
                        WHERE session_id = :session_id
                    """),
                        {"session_id": session_ids["second"]},
                    )
                    .mappings()
                    .first()
                )

            if (
                lock_wait is not None
                and lock_wait["wait_type"] is not None
                and lock_wait["wait_type"].startswith("LCK_M_")
                and lock_wait["blocking_session_id"] == session_ids["first"]
            ):
                break

            time.sleep(0.05)

        assert lock_wait is not None, (
            "Second SQL Server session was not found in active requests"
        )

        assert lock_wait["wait_type"] is not None and lock_wait["wait_type"].startswith(
            "LCK_M_"
        ), f"Second transaction was not waiting for a lock: {lock_wait}"

        assert lock_wait["blocking_session_id"] == session_ids["first"], (
            f"Unexpected blocking session: {lock_wait}"
        )

    finally:
        allow_first_commit.set()

        first_thread.join(timeout=20)

        if second_thread.ident is not None:
            second_thread.join(timeout=20)

    assert not first_thread.is_alive()
    assert not second_thread.is_alive()

    assert errors == []

    assert outcomes.count("first_success") + outcomes.count("second_success") == 1

    assert outcomes.count("second_rejected") == 1

    # Verify final balances using a fresh session.
    verify_db = SessionLocal()

    try:
        adapter = WalletAdapter(verify_db, FakeClock(now))
        balances = adapter.get_balances(wallet_id)

        assert balances.available == Decimal("20.00")
        assert balances.held == Decimal("80.00")

        verify_db.rollback()

    finally:
        verify_db.close()
