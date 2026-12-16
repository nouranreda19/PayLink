import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from decimal import Decimal
from unittest.mock import Mock
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.orm import sessionmaker

from app.modules.accounts_wallet.models import LedgerEntry, User, Wallet
from app.modules.accounts_wallet.repo.wallet_adapter import WalletAdapter
from app.modules.audit.repo.audit_adapter import AuditAdapter
from app.modules.biller_catalog.models import Biller, BillerService
from app.modules.payments.commands import (
    HandleBillerCallbackCommand,
    ResolveSettlementPaymentCommand,
    RetryUnknownPaymentCommand,
)
from app.modules.payments.locking import get_payment_for_update
from app.modules.payments.models import Payment
from app.modules.payments.service import PaymentService
from app.shared.clock import FakeClock
from app.shared.database import engine
from app.shared.ports.audit_service import AuditActor
from app.shared.ports.biller_port import BillerPayResult, BillerPayStatus

EXPECTED_DATABASE = "PayLink_WalletConcurrencyTest"


@pytest.mark.parametrize(
    "second_operation",
    ["reconciliation", "callback", "retry"],
)
def test_concurrent_settlement_resolution(second_operation):
    if (
        engine.dialect.name != "mssql"
        or engine.url.database != EXPECTED_DATABASE
    ):
        pytest.skip("Requires dedicated SQL Server concurrency database")

    with engine.connect() as connection:
        actual_database = connection.execute(
            text("SELECT DB_NAME()")
        ).scalar_one()

    if actual_database != EXPECTED_DATABASE:
        pytest.skip("Incorrect test database")
    session_factory = sessionmaker(
        bind=engine,
        autoflush=False,
        expire_on_commit=False,
    )

    now = datetime.now(UTC)
    clock = FakeClock(now)

    customer_id = str(uuid4())
    agent_id = str(uuid4())
    customer_wallet_id = str(uuid4())
    agent_wallet_id = str(uuid4())
    biller_id = str(uuid4())
    service_id = str(uuid4())
    payment_id = str(uuid4())
    payment_ref = f"PAY-{uuid4().hex}"

    actor = AuditActor(
        actor_id=customer_id,
        actor_role="CUSTOMER",
    )

    # Prepare independent test records.
    with session_factory() as db:
        for user_id, role in (
            (customer_id, "customer"),
            (agent_id, "agent"),
        ):
            db.add(
                User(
                    id=user_id,
                    full_name=f"Concurrency Test {role}",
                    phone_number=f"01{uuid4().int % 10**9:09d}",
                    email=f"{uuid4().hex}@example.com",
                    password_hash="test-password-hash",
                    role=role,
                    verification_level="basic",
                    status="active",
                    created_at=now,
                )
            )

        db.add(
            Biller(
                id=biller_id,
                code=f"TEST-{uuid4().hex[:12]}",
                name="Concurrency Test Biller",
                protocol="MOCK",
                is_active=True,
                fee_type="FIXED",
                fixed_fee=Decimal("5.00"),
                commission_rate=Decimal("0.10"),
            )
        )

        db.flush()

        db.add_all(
            [
                Wallet(
                    id=customer_wallet_id,
                    user_id=customer_id,
                    currency="EGP",
                    created_at=now,
                ),
                Wallet(
                    id=agent_wallet_id,
                    user_id=agent_id,
                    currency="EGP",
                    created_at=now,
                ),
                BillerService(
                    id=service_id,
                    biller_id=biller_id,
                    code="TEST-SERVICE",
                    name="Concurrency Test Service",
                    required_fields_schema={},
                    is_active=True,
                ),
            ]
        )

        db.flush()

        db.add(
            Payment(
                id=payment_id,
                reference=payment_ref,
                idempotency_key=f"IDEM-{uuid4().hex}",
                request_hash="test-request-hash",
                customer_id=customer_id,
                agent_id=agent_id,
                biller_id=biller_id,
                service_id=service_id,
                customer_inputs={},
                bill_amount=Decimal("100.00"),
                service_fee=Decimal("5.00"),
                total_amount=Decimal("105.00"),
                agent_commission=Decimal("2.00"),
                state="Unknown",
                retry_count=0,
                unknown_since=now,
                created_at=now,
                updated_at=now,
            )
        )

        db.flush()

        wallet_adapter = WalletAdapter(db, clock)

        wallet_adapter.credit(
            UUID(customer_wallet_id),
            Decimal("20000.00"),
            "Initial test funding",
            entry_type="TOP_UP",
            actor=actor,
        )

        wallet_adapter.hold(
            UUID(customer_wallet_id),
            Decimal("105.00"),
            payment_ref,
            actor=actor,
        )

        db.commit()

    def build_service(db):
        biller = Mock()

        biller.query_status.return_value = BillerPayResult(
            status=BillerPayStatus.CONFIRMED,
            biller_ref="TEST-CONFIRMED",
        )

        return PaymentService(
            db=db,
            clock=clock,
            wallet_port=WalletAdapter(db, clock),
            biller_port=biller,
            catalog_port=Mock(),
            fee_port=Mock(),
            fraud_port=Mock(),
            audit_service=AuditAdapter(db, clock),
            event_publisher=Mock(),
        )

    first_locked = threading.Event()
    allow_first_resolution = threading.Event()
    second_started = threading.Event()

    session_ids = {}

    def first_resolution():
        with session_factory() as db:
            session_ids["first"] = db.execute(
                text("SELECT @@SPID")
            ).scalar_one()

            payment = get_payment_for_update(db, payment_ref)

            assert payment is not None
            assert payment.state == "Unknown"

            first_locked.set()

            if not allow_first_resolution.wait(timeout=30):
                raise TimeoutError("First resolution was not released")

            ResolveSettlementPaymentCommand(
                service=build_service(db),
                payment_ref=payment_ref,
                confirmed=True,
            ).execute()

    def second_resolution():
        with session_factory() as db:
            session_ids["second"] = db.execute(
                text("SELECT @@SPID")
            ).scalar_one()

            service = build_service(db)

            if second_operation == "reconciliation":
                command = ResolveSettlementPaymentCommand(
                    service=service,
                    payment_ref=payment_ref,
                    confirmed=True,
                )

            elif second_operation == "callback":
                command = HandleBillerCallbackCommand(
                    service=service,
                    payment_ref=payment_ref,
                    status=BillerPayStatus.CONFIRMED,
                    external_ref="CONCURRENT-CALLBACK",
                )

            else:
                command = RetryUnknownPaymentCommand(
                    service=service,
                    payment_ref=payment_ref,
                )

            second_started.set()

            command.execute()

            service.biller_port.query_status.assert_not_called()

    with ThreadPoolExecutor(max_workers=2) as executor:
        first_future = executor.submit(first_resolution)

        try:
            assert first_locked.wait(timeout=10)

            second_future = executor.submit(second_resolution)

            assert second_started.wait(timeout=10)

            assert session_ids["first"] != session_ids["second"]

            lock_wait = None
            deadline = time.monotonic() + 10

            while time.monotonic() < deadline:
                with engine.connect() as monitor:
                    lock_wait = (
                        monitor.execute(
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
                    and lock_wait["blocking_session_id"]
                    == session_ids["first"]
                ):
                    break

                time.sleep(0.05)

            assert lock_wait is not None

            assert lock_wait["wait_type"] is not None
            assert lock_wait["wait_type"].startswith("LCK_M_")

            assert (
                lock_wait["blocking_session_id"]
                == session_ids["first"]
            )

        finally:
            allow_first_resolution.set()

        first_future.result(timeout=20)
        second_future.result(timeout=20)

    # Verify the final financial results in a fresh session.
    with session_factory() as db:
        payment = db.get(Payment, payment_id)

        assert payment is not None
        assert payment.state == "Completed"

        entries = (
            db.query(LedgerEntry)
            .filter(LedgerEntry.payment_id == payment_id)
            .all()
        )

        entry_types = [entry.entry_type for entry in entries]

        assert entry_types.count("HOLD") == 1
        assert entry_types.count("CAPTURE") == 1
        assert entry_types.count("COMMISSION_CREDIT") == 1
        assert entry_types.count("RELEASE") == 0

        adapter = WalletAdapter(db, clock)

        customer_balances = adapter.get_balances(
            UUID(customer_wallet_id)
        )

        agent_balances = adapter.get_balances(
            UUID(agent_wallet_id)
        )

        assert customer_balances.available == Decimal("19895.00")
        assert customer_balances.held == Decimal("0.00")
        assert agent_balances.available == Decimal("2.00")
        assert agent_balances.held == Decimal("0.00")

        db.rollback()
