import json
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from decimal import Decimal
from unittest.mock import Mock
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.modules.accounts_wallet.models import LedgerEntry, User, Wallet
from app.modules.accounts_wallet.repo.wallet_adapter import WalletAdapter
from app.modules.audit.models import AuditLog
from app.modules.biller_catalog.models import Biller, BillerService
from app.modules.payments.models import Payment, PaymentStateHistory
from app.modules.reconciliation.consumer import ReconciliationConsumer
from app.modules.reconciliation.events import (
    SettlementFileReceived,
    reconciliation_completion_id,
)
from app.modules.reconciliation.models import ReconciliationItem, SettlementFile
from app.modules.reconciliation.publisher import ReconciliationPublisher
from app.modules.reconciliation.repository import ReconciliationRepository
from app.modules.reconciliation.router import router
from app.modules.reconciliation.scheduler import ReconciliationScheduler
from app.modules.reconciliation.storage import SettlementStorage
from app.modules.reconciliation.workflow import ReconciliationWorkflow
from app.shared.clock import FakeClock
from app.shared.database import Base, SessionLocal, engine
from app.shared.ports.audit_service import AuditActor
from app.shared.security.dependencies import get_current_user

EXPECTED_DATABASE = "PayLink_WalletConcurrencyTest"
BASE_URL = "/api/v1/reconciliation"


@pytest.fixture
def settlement_case(tmp_path):
    # Only create or modify records in the dedicated concurrency database.
    if engine.dialect.name != "mssql" or engine.url.database != EXPECTED_DATABASE:
        pytest.skip("Requires dedicated SQL Server concurrency database")

    with engine.connect() as connection:
        if connection.execute(text("SELECT DB_NAME()")).scalar_one() != EXPECTED_DATABASE:
            pytest.skip("Incorrect test database")

    Base.metadata.create_all(bind=engine)

    ids = {
        name: str(uuid4())
        for name in (
            "customer", "agent", "customer_wallet", "agent_wallet",
            "biller", "service", "payment", "file",
        )
    }

    now = datetime.now(UTC)
    clock = FakeClock(now)
    payment_ref = f"PAY-{uuid4().hex}"
    storage = SettlementStorage(str(tmp_path))
    ids["reference"] = payment_ref

    try:
        with SessionLocal() as db:
            for role in ("customer", "agent"):
                db.add(
                    User(
                        id=ids[role],
                        full_name=f"Workflow Concurrency {role}",
                        phone_number=f"01{uuid4().int % 10**9:09d}",
                        email=f"{uuid4().hex}@example.com",
                        password_hash="test-password-hash",
                        role=role,
                        verification_level="basic",
                        status="ACTIVE",
                        created_at=now,
                    )
                )

            db.add(
                Biller(
                    id=ids["biller"],
                    code=f"TEST-{uuid4().hex[:12]}",
                    name="Workflow Concurrency Biller",
                    protocol="MOCK",
                    is_active=True,
                    fee_type="FIXED",
                    fixed_fee=Decimal("5.00"),
                    commission_rate=Decimal("0.10"),
                )
            )
            db.flush()

            for role in ("customer", "agent"):
                db.add(
                    Wallet(
                        id=ids[f"{role}_wallet"],
                        user_id=ids[role],
                        currency="EGP",
                        created_at=now,
                    )
                )

            db.add(
                BillerService(
                    id=ids["service"],
                    biller_id=ids["biller"],
                    code="TEST-SERVICE",
                    name="Workflow Concurrency Service",
                    required_fields_schema={},
                    is_active=True,
                )
            )
            db.flush()

            db.add(
                Payment(
                    id=ids["payment"],
                    reference=payment_ref,
                    idempotency_key=f"IDEM-{uuid4().hex}",
                    request_hash="test-request-hash",
                    customer_id=ids["customer"],
                    agent_id=ids["agent"],
                    biller_id=ids["biller"],
                    service_id=ids["service"],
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
            db.add(
                SettlementFile(
                    id=ids["file"],
                    biller_id=ids["biller"],
                    settlement_date=now.astimezone(ZoneInfo("Africa/Cairo")).date(),
                    file_name="concurrency.csv",
                    uploaded_at=now,
                )
            )
            db.flush()

            adapter = WalletAdapter(db, clock)
            actor = AuditActor(actor_id=ids["customer"], actor_role="CUSTOMER")
            adapter.credit(
                UUID(ids["customer_wallet"]),
                Decimal("1000.00"),
                "Concurrency test funding",
                entry_type="TOP_UP",
                actor=actor,
            )
            adapter.hold(
                UUID(ids["customer_wallet"]),
                Decimal("105.00"),
                payment_ref,
                actor=actor,
            )
            db.commit()

        storage.save(
            ids["file"],
            f"payment_reference,amount,status\n{payment_ref},100.00,Completed\n",
        )

        yield ids, storage, clock

    finally:
        # Remove only records created by this test, in foreign-key order.
        with SessionLocal() as db:
            wallet_ids = [ids["customer_wallet"], ids["agent_wallet"]]
            user_ids = [ids["customer"], ids["agent"]]
            db.query(AuditLog).filter(AuditLog.actor_id.in_(user_ids)).delete(
                synchronize_session=False
            )
            db.query(ReconciliationItem).filter_by(
                settlement_file_id=ids["file"]
            ).delete(synchronize_session=False)
            db.query(PaymentStateHistory).filter_by(
                payment_id=ids["payment"]
            ).delete(synchronize_session=False)
            db.query(LedgerEntry).filter(
                LedgerEntry.wallet_id.in_(wallet_ids)
            ).delete(synchronize_session=False)
            db.query(SettlementFile).filter_by(id=ids["file"]).delete(
                synchronize_session=False
            )
            db.query(Payment).filter_by(id=ids["payment"]).delete(
                synchronize_session=False
            )
            db.query(Wallet).filter(Wallet.id.in_(wallet_ids)).delete(
                synchronize_session=False
            )
            db.query(BillerService).filter_by(id=ids["service"]).delete(
                synchronize_session=False
            )
            db.query(Biller).filter_by(id=ids["biller"]).delete(
                synchronize_session=False
            )
            db.query(User).filter(User.id.in_(user_ids)).delete(
                synchronize_session=False
            )
            db.commit()


def wait_for_file_lock_waiters(file_id, expected):
    # SQL Server exposes the first 32 characters of an application lock name.
    prefix = f"paylink:settlement:{file_id}"[:32]
    deadline = time.monotonic() + 7
    waiting = 0

    while time.monotonic() < deadline:
        with engine.connect() as connection:
            waiting = connection.execute(
                text("""
                    SELECT COUNT(DISTINCT request_session_id)
                    FROM sys.dm_tran_locks
                    WHERE resource_type = 'APPLICATION'
                      AND resource_database_id = DB_ID()
                      AND resource_description LIKE :prefix
                      AND request_status = 'WAIT'
                """),
                {"prefix": f"%{prefix}%"},
            ).scalar_one()

        if waiting >= expected:
            return

        time.sleep(0.05)

    pytest.fail(f"Expected {expected} SQL Server lock waiters, observed {waiting}")


@pytest.mark.parametrize("first_path", ["consumer", "scheduler", "api"])
def test_full_workflow_concurrency(settlement_case, monkeypatch, first_path):
    ids, storage, clock = settlement_case
    file_id = ids["file"]

    # Real workflow, SQL Server locks, DB sessions, storage and wallet adapters.
    # Isolate RabbitMQ and auth so this regression is safe and repeatable in CI.
    completion_publisher = Mock(spec=ReconciliationPublisher)
    payment_publisher = Mock()

    monkeypatch.setattr(
        "app.modules.payments.factory.RabbitMQEventPublisher",
        lambda: payment_publisher,
    )
    for module in ("consumer", "router"):
        monkeypatch.setattr(
            f"app.modules.reconciliation.{module}.SettlementStorage",
            lambda: storage,
        )

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_current_user] = lambda: User(
        id=str(uuid4()), role="SUPPORT", status="ACTIVE"
    )

    # Observe the actual workflow without replacing its logic or SQL lock.
    original_process = ReconciliationWorkflow.process_existing_file
    first_entered = threading.Event()
    allow_processing = threading.Event()
    process_calls = []

    def gated_process(workflow, requested_file_id):
        assert requested_file_id == file_id
        process_calls.append(requested_file_id)
        first_entered.set()
        if not allow_processing.wait(timeout=20):
            raise TimeoutError("Workflow was not released")
        return original_process(workflow, requested_file_id)

    monkeypatch.setattr(
        ReconciliationWorkflow, "process_existing_file", gated_process
    )

    channel = Mock()
    method = Mock(delivery_tag=1, redelivered=False)
    body = json.dumps(SettlementFileReceived(file_id).to_dict()).encode("utf-8")

    def run_consumer():
        consumer = ReconciliationConsumer(publisher=completion_publisher)
        consumer.on_message(channel, method, None, body)

    def run_scheduler():
        with SessionLocal() as db:
            scheduler = ReconciliationScheduler(
                ReconciliationRepository(db), storage, completion_publisher
            )
            # Isolate the test file from unrelated records in the shared test DB.
            scheduler.get_pending_file_ids = lambda: [file_id]
            return scheduler.run_pending_files()

    with TestClient(app) as client:
        def run_api():
            response = client.post(f"{BASE_URL}/{file_id}/run")
            assert response.status_code == 200, response.text
            return response.json()

        operations = {
            "consumer": run_consumer,
            "scheduler": run_scheduler,
            "api": run_api,
        }

        with ThreadPoolExecutor(max_workers=3) as executor:
            futures = {first_path: executor.submit(operations[first_path])}

            try:
                assert first_entered.wait(timeout=10), (
                    "The first path did not enter the workflow"
                )

                for name, operation in operations.items():
                    if name != first_path:
                        futures[name] = executor.submit(operation)

                # Both competitors must really be waiting at SQL Server.
                # A sleep or successful final balance alone is not proof.
                wait_for_file_lock_waiters(file_id, expected=2)
                assert process_calls == [file_id]

            finally:
                allow_processing.set()

            results = {
                name: future.result(timeout=30)
                for name, future in futures.items()
            }

        assert results["scheduler"]["failed"] == 0
        assert results["api"]["total_payments"] == 1
        assert results["api"]["matched"] == 1
        assert results["api"]["discrepancies"] == 0

        report_response = client.get(f"{BASE_URL}/{file_id}/report")
        assert report_response.status_code == 200
        assert report_response.json() == results["api"]

    assert process_calls == [file_id]
    channel.basic_ack.assert_called_once_with(delivery_tag=1)
    channel.basic_nack.assert_not_called()

    completion_publisher.publish_reconciliation_completed.assert_called_once()
    completion = (
        completion_publisher.publish_reconciliation_completed.call_args.args[0]
    )
    assert completion.settlement_file_id == file_id
    assert completion.event_id == reconciliation_completion_id(file_id)
    assert (completion.total_payments, completion.matched, completion.discrepancies) == (
        1, 1, 0
    )

    payment_publisher.publish.assert_called_once()
    assert payment_publisher.publish.call_args.kwargs["routing_key"] == "payment.completed"
    assert storage.is_processed(file_id)
    assert storage.is_event_published(file_id)

    with SessionLocal() as db:
        payment = db.get(Payment, ids["payment"])
        assert payment.state == "Completed"

        entries = db.query(LedgerEntry).filter_by(payment_id=payment.id).all()
        assert Counter(entry.entry_type for entry in entries) == {
            "HOLD": 1,
            "CAPTURE": 1,
            "COMMISSION_CREDIT": 1,
        }

        history = db.query(PaymentStateHistory).filter_by(payment_id=payment.id).all()
        assert len(history) == 1
        assert history[0].from_state == "Unknown"
        assert history[0].to_state == "Completed"
        assert history[0].triggered_by == "RECONCILIATION"

        items = ReconciliationRepository(db).get_report(file_id)
        assert len(items) == 1
        assert items[0].payment_id == payment.id
        assert items[0].resolution_status == "MATCHED"

        adapter = WalletAdapter(db, clock)
        customer = adapter.get_balances(UUID(ids["customer_wallet"]))
        agent = adapter.get_balances(UUID(ids["agent_wallet"]))
        assert customer.available == Decimal("895.00")
        assert customer.held == Decimal("0.00")
        assert agent.available == Decimal("2.00")
        assert agent.held == Decimal("0.00")
