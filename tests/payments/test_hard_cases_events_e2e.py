import threading
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.integrations.billers.aquaco import AquaCoAdapter
from app.main import app
from app.modules.accounts_wallet.models import User, Wallet
from app.modules.accounts_wallet.repo.wallet_adapter import WalletAdapter
from app.modules.audit.repo.audit_adapter import AuditAdapter
from app.modules.biller_catalog.models import Biller, BillerService
from app.modules.biller_catalog.service import CatalogService
from app.modules.fees.service import FeeService
from app.modules.notifications.domain.events import PaymentFailed
from app.modules.notifications.service.templates import build_notification_message
from app.modules.payments.commands import (
    HandleBillerCallbackCommand,
    PaymentCommandInvoker,
)
from app.modules.payments.fraud_adapter import ConfigFraudAdapter
from app.modules.payments.router import get_payment_service
from app.modules.payments.schemas import PayBillRequest
from app.modules.payments.service import IdempotencyConflictError, PaymentService
from app.shared.clock import FakeClock
from app.shared.config_service import ConfigService
from app.shared.database import Base
from app.shared.ports.audit_service import AuditActor
from app.shared.ports.biller_port import BillerPayStatus
from app.shared.ports.event_publisher_port import NoOpEventPublisher
from app.shared.security.dependencies import get_current_user
from tests.payments.fakes import FakeBillerPort


@pytest.fixture
def e2e_env(monkeypatch, tmp_path):
    monkeypatch.setenv("AGENT_COMMISSION_RATE", "0.40")
    db_file = tmp_path / "e2e_payments.db"
    test_engine = create_engine(
        f"sqlite:///{db_file}",
        connect_args={"check_same_thread": False},
    )
    TestSessionLocal = sessionmaker(
        bind=test_engine,
        autocommit=False,
        autoflush=False,
    )
    Base.metadata.create_all(bind=test_engine)

    db = TestSessionLocal()
    clock = FakeClock()
    config_service = ConfigService(db)
    config_service.initialize_config(
        idempotency_retention_hours=24,
    )

    cust_id = UUID("11111111-1111-1111-1111-111111111111")
    agent_id = UUID("55555555-5555-5555-5555-555555555555")
    biller_id = UUID("22222222-2222-2222-2222-222222222222")
    service_id = UUID("33333333-3333-3333-3333-333333333333")

    db.add(
        User(
            id=str(cust_id),
            full_name="Noor Customer",
            phone_number="01000000001",
            email="noor@example.com",
            password_hash="hashed",
            role="CUSTOMER",
            verification_level="VERIFIED",
            status="active",
            created_at=clock.now(),
        )
    )
    db.add(
        User(
            id=str(agent_id),
            full_name="Ali Agent",
            phone_number="01000000002",
            email="agent@example.com",
            password_hash="hashed",
            role="AGENT",
            verification_level="VERIFIED",
            status="active",
            created_at=clock.now(),
        )
    )

    cust_wallet_id = UUID("aaaa1111-1111-1111-1111-111111111111")
    agent_wallet_id = UUID("bbbb2222-2222-2222-2222-222222222222")

    db.add(
        Wallet(
            id=str(cust_wallet_id),
            user_id=str(cust_id),
            currency="EGP",
            created_at=clock.now(),
        )
    )
    db.add(
        Wallet(
            id=str(agent_wallet_id),
            user_id=str(agent_id),
            currency="EGP",
            created_at=clock.now(),
        )
    )

    db.add(
        Biller(
            id=str(biller_id),
            code="TOPUPNET",
            name="TopUpNet",
            protocol="ASYNC_WEBHOOK",
            is_active=True,
            fee_type="percentage",
            percentage_rate=Decimal("0.015"),
            min_fee=Decimal("1.00"),
            commission_rate=Decimal("0.40"),
        )
    )
    db.add(
        BillerService(
            id=str(service_id),
            biller_id=str(biller_id),
            code="MOBILE_TOPUP",
            name="Mobile Top-Up",
            required_fields_schema={"phone_number": "string"},
            is_active=True,
        )
    )
    db.commit()

    wallet_adapter = WalletAdapter(db=db, clock=clock)
    wallet_adapter.credit(
        wallet_id=cust_wallet_id,
        amount=Decimal("400.00"),
        reason="Initial top-up",
        entry_type="TOP_UP",
        actor=AuditActor(
            actor_id=str(cust_id),
            actor_role="CUSTOMER",
        ),
    )
    db.commit()

    biller = FakeBillerPort()
    publisher = NoOpEventPublisher()

    service = PaymentService(
        db=db,
        clock=clock,
        wallet_port=wallet_adapter,
        biller_port=biller,
        catalog_port=CatalogService(db),
        fee_port=FeeService(db),
        fraud_port=ConfigFraudAdapter(
            db=db,
            clock=clock,
            config_service=config_service,
        ),
        audit_service=AuditAdapter(db, clock),
        config_service=config_service,
        event_publisher=publisher,
    )

    yield {
        "db": db,
        "session_factory": TestSessionLocal,
        "clock": clock,
        "service": service,
        "wallet": wallet_adapter,
        "biller": biller,
        "publisher": publisher,
        "cust_id": str(cust_id),
        "agent_id": str(agent_id),
        "biller_id": str(biller_id),
        "service_id": str(service_id),
        "cust_wallet_id": cust_wallet_id,
        "agent_wallet_id": agent_wallet_id,
    }

    db.close()
    test_engine.dispose()


def test_hard_case_1_idempotency_repeat_and_payload_conflict(e2e_env):
    svc = e2e_env["service"]
    biller = e2e_env["biller"]
    wallet = e2e_env["wallet"]
    biller.next_pay_status = BillerPayStatus.CONFIRMED

    req = PayBillRequest(
        customer_id=e2e_env["cust_id"],
        biller_id=e2e_env["biller_id"],
        service_id=e2e_env["service_id"],
        customer_inputs={"phone_number": "01012345678"},
        bill_amount=Decimal("200.00"),
        total_amount=Decimal("203.00"),
    )

    first = svc.pay_bill(idempotency_key="hc1-key", req=req)
    second = svc.pay_bill(idempotency_key="hc1-key", req=req)

    assert first.reference == second.reference
    assert first.state == "Completed"
    assert len(biller.pay_calls) == 1

    balances = wallet.get_balances(e2e_env["cust_wallet_id"])
    assert balances.available == Decimal("197.00")
    assert balances.held == Decimal("0.00")

    # Different payload with same key must be rejected (409).
    modified_req = req.model_copy(
        update={
            "bill_amount": Decimal("100.00"),
            "total_amount": Decimal("101.50"),
        }
    )
    with pytest.raises(IdempotencyConflictError):
        svc.pay_bill(idempotency_key="hc1-key", req=modified_req)


def test_hard_case_2_timeout_vs_late_and_duplicate_callback_race(e2e_env):
    svc = e2e_env["service"]
    clock = e2e_env["clock"]
    biller = e2e_env["biller"]
    wallet = e2e_env["wallet"]
    publisher = e2e_env["publisher"]

    biller.next_pay_status = BillerPayStatus.ACCEPTED

    payment = svc.pay_bill(
        idempotency_key="hc2-key",
        req=PayBillRequest(
            customer_id=e2e_env["cust_id"],
            biller_id=e2e_env["biller_id"],
            service_id=e2e_env["service_id"],
            customer_inputs={"phone_number": "01012345678"},
            bill_amount=Decimal("200.00"),
            total_amount=Decimal("203.00"),
            agent_id=e2e_env["agent_id"],
        ),
    )

    assert payment.state == "SentToBiller"

    # 300 seconds pass with no callback -> Unknown, funds stay held.
    clock.advance(seconds=301)
    processed = PaymentCommandInvoker(svc).run_due_tasks()
    assert processed == 1

    detail_unknown = svc.get_payment_detail(payment.reference)
    assert detail_unknown.state == "Unknown"

    balances_held = wallet.get_balances(e2e_env["cust_wallet_id"])
    assert balances_held.available == Decimal("197.00")
    assert balances_held.held == Decimal("203.00")

    # Late success callback arrives while in Unknown.
    HandleBillerCallbackCommand(
        service=svc,
        payment_ref=payment.reference,
        status=BillerPayStatus.CONFIRMED,
        external_ref="TOPUP-999",
        payload_json={"status": "success"},
    ).execute()

    # Duplicate success callback -> ignored and logged.
    HandleBillerCallbackCommand(
        service=svc,
        payment_ref=payment.reference,
        status=BillerPayStatus.CONFIRMED,
        external_ref="TOPUP-999",
        payload_json={"status": "success"},
    ).execute()

    # Conflicting failed callback -> ignored, logged, flagged.
    HandleBillerCallbackCommand(
        service=svc,
        payment_ref=payment.reference,
        status=BillerPayStatus.REFUSED,
        external_ref="TOPUP-1000",
        payload_json={"status": "failed"},
        reason="Late contradiction",
    ).execute()

    detail_final = svc.get_payment_detail(payment.reference)

    assert detail_final.state == "Completed"
    assert detail_final.has_conflicting_callback is True
    assert len(detail_final.callbacks) == 3
    assert detail_final.callbacks[0].is_duplicate is False
    assert detail_final.callbacks[1].is_duplicate is True
    assert detail_final.callbacks[2].is_conflicting is True

    # Agent earned 40% of 3.00 = 1.20 EGP once.
    agent_bal = wallet.get_balances(e2e_env["agent_wallet_id"])
    assert agent_bal.available == Decimal("1.20")

    assert any(
        rk == "payment.completed"
        for rk, _ in publisher.events
    )


def test_hard_case_3_aquaco_refusal_refunds_and_notifies_customer(
    e2e_env,
    monkeypatch,
):
    """AquaCo business refusal refunds the hold and publishes a clear failure event."""
    db = e2e_env["db"]
    svc = e2e_env["service"]
    wallet = e2e_env["wallet"]
    publisher = e2e_env["publisher"]

    # Reconfigure the fixture's biller and service for AquaCo.
    biller_row = db.query(Biller).filter(
        Biller.id == e2e_env["biller_id"]
    ).one()

    biller_row.code = "AQUA_CO"
    biller_row.name = "AquaCo"
    biller_row.protocol = "SOAP"

    service_row = db.query(BillerService).filter(
        BillerService.id == e2e_env["service_id"]
    ).one()

    service_row.code = "WATER"
    service_row.name = "Water Bill"
    service_row.required_fields_schema = {
        "account_number": "string"
    }

    db.commit()

    # Use the real AquaCo adapter and simulate its SOAP business-error response.
    aquaco = AquaCoAdapter()

    def fake_send(operation, fields):
        assert operation == "PayBill"
        assert fields["accountNumber"] == "INVALID-001"

        return {
            "soap_fault": {
                "error_code": "INVALID_ACCOUNT",
                "message": "The account number is invalid",
            }
        }

    monkeypatch.setattr(aquaco, "_send_soap", fake_send)
    svc.biller_port = aquaco

    payment = svc.pay_bill(
        idempotency_key="hc3-aquaco-invalid-account",
        req=PayBillRequest(
            customer_id=e2e_env["cust_id"],
            biller_id=e2e_env["biller_id"],
            service_id=e2e_env["service_id"],
            customer_inputs={
                "account_number": "INVALID-001"
            },
            bill_amount=Decimal("200.00"),
            total_amount=Decimal("203.00"),
        ),
    )

    # Payment must finish as Refunded after the explicit biller refusal.
    assert payment.state == "Refunded"

    # The customer's original balance is restored and no funds remain held.
    balances = wallet.get_balances(e2e_env["cust_wallet_id"])
    assert balances.available == Decimal("400.00")
    assert balances.held == Decimal("0.00")

    # Verify the payment state history.
    detail = svc.get_payment_detail(payment.reference)

    assert [item.to_state for item in detail.state_history] == [
        "Initiated",
        "FundsHeld",
        "SentToBiller",
        "Failed",
        "Refunded",
    ]

    # Verify the published failure event preserves AquaCo's exact reason.
    assert len(publisher.events) == 1
    routing_key, payload = publisher.events[0]

    expected_reason = (
        "AquaCo refused the payment: "
        "INVALID_ACCOUNT - The account number is invalid"
    )

    assert routing_key == "payment.failed"
    assert payload["reason"] == expected_reason
    assert payload["funds_returned"] is True
    assert payload["state"] == "Refunded"

    # Verify the customer-facing notification includes the reason and refund.
    event = PaymentFailed(
        payment_id=payload["payment_id"],
        user_id=payload["user_id"],
        payment_reference=payload["payment_reference"],
        reason=payload["reason"],
        funds_returned=payload["funds_returned"],
    )

    message = build_notification_message(event)

    assert payment.reference in message
    assert "INVALID_ACCOUNT" in message
    assert "The account number is invalid" in message
    assert "funds have been returned" in message


def test_hard_case_4_simultaneous_payments_balance_covers_only_one(e2e_env):
    """US-29: Wallet has 400.00 EGP; two simultaneous payments of 352.50 EGP arrive."""
    db = e2e_env["db"]

    # Update biller to fixed 2.50 fee.
    # 350.00 + 2.50 = 352.50 EGP.
    biller_row = db.query(Biller).filter(
        Biller.id == e2e_env["biller_id"]
    ).one()

    biller_row.fee_type = "fixed"
    biller_row.fixed_fee = Decimal("2.50")
    db.commit()

    biller = e2e_env["biller"]
    biller.next_pay_status = BillerPayStatus.ACCEPTED

    barrier = threading.Barrier(2)
    results = []
    lock = threading.Lock()

    def run_payment(idx: int):
        local_db = e2e_env["session_factory"]()

        try:
            cfg = ConfigService(local_db)

            local_svc = PaymentService(
                db=local_db,
                clock=e2e_env["clock"],
                wallet_port=WalletAdapter(
                    db=local_db,
                    clock=e2e_env["clock"],
                ),
                biller_port=biller,
                catalog_port=CatalogService(local_db),
                fee_port=FeeService(local_db),
                fraud_port=ConfigFraudAdapter(
                    db=local_db,
                    clock=e2e_env["clock"],
                    config_service=cfg,
                ),
                audit_service=AuditAdapter(
                    local_db,
                    e2e_env["clock"],
                ),
                config_service=cfg,
                event_publisher=e2e_env["publisher"],
            )

            barrier.wait(timeout=5)

            res = local_svc.pay_bill(
                idempotency_key=f"hc4-concurrent-{idx}",
                req=PayBillRequest(
                    customer_id=e2e_env["cust_id"],
                    biller_id=e2e_env["biller_id"],
                    service_id=e2e_env["service_id"],
                    customer_inputs={
                        "phone_number": "01012345678"
                    },
                    bill_amount=Decimal("350.00"),
                    total_amount=Decimal("352.50"),
                ),
            )

            with lock:
                results.append(res)

        finally:
            local_db.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(run_payment, 1)
        f2 = pool.submit(run_payment, 2)

        f1.result()
        f2.result()

    states = sorted(r.state for r in results)

    assert states == ["Rejected", "SentToBiller"]
    assert len(biller.pay_calls) == 1

    balances = e2e_env["wallet"].get_balances(
        e2e_env["cust_wallet_id"]
    )

    assert balances.available == Decimal("47.50")
    assert balances.held == Decimal("352.50")
    assert balances.available >= Decimal("0.00")


def test_support_search_agent_payment_and_broker_events_e2e(e2e_env):
    """End-to-end demo scenario covering inquiry, agent payment, events, and support search."""
    svc = e2e_env["service"]
    biller = e2e_env["biller"]
    publisher = e2e_env["publisher"]

    biller.next_inquiry_amount = Decimal("200.00")
    biller.next_pay_status = BillerPayStatus.CONFIRMED

    app.dependency_overrides[get_payment_service] = lambda: svc

    app.dependency_overrides[get_current_user] = lambda: User(
        id="support-e2e-user",
        role="support",
    )

    try:
        client = TestClient(app)

        # 1. Bill inquiry.
        inq_resp = client.post(
            "/api/v1/payments/inquire",
            json={
                "customer_id": e2e_env["cust_id"],
                "biller_id": e2e_env["biller_id"],
                "service_id": e2e_env["service_id"],
                "input_fields": {
                    "phone_number": "01099998888"
                },
            },
        )

        assert inq_resp.status_code == 200

        inq_data = inq_resp.json()

        assert Decimal(inq_data["service_fee"]) == Decimal("3.00")
        assert Decimal(inq_data["total_amount"]) == Decimal("203.00")

        # 2. Agent pays on behalf of customer.
        pay_resp = client.post(
            "/api/v1/payments/pay",
            headers={
                "Idempotency-Key": "demo-e2e-agent-1"
            },
            json={
                "customer_id": e2e_env["cust_id"],
                "agent_id": e2e_env["agent_id"],
                "biller_id": e2e_env["biller_id"],
                "service_id": e2e_env["service_id"],
                "customer_inputs": {
                    "phone_number": "01099998888"
                },
                "bill_amount": "200.00",
                "total_amount": "203.00",
            },
        )

        assert pay_resp.status_code == 201

        pay_data = pay_resp.json()

        assert pay_data["state"] == "Completed"
        assert Decimal(pay_data["agent_commission"]) == Decimal("1.20")

        # 3. Verify event published for broker.
        assert len(publisher.events) == 1

        routing_key, event_payload = publisher.events[0]

        assert routing_key == "payment.completed"
        assert event_payload["payment_ref"] == pay_data["reference"]
        assert event_payload["agent_commission"] == "1.20"

        # 4. Support searches by agent_id and opens full payment detail.
        search_resp = client.get(
            "/api/v1/payments/search",
            params={
                "agent_id": e2e_env["agent_id"],
                "state": "Completed",
            },
        )

        assert search_resp.status_code == 200

        search_data = search_resp.json()

        assert search_data["total"] == 1
        assert search_data["items"][0]["reference"] == pay_data["reference"]

        detail_resp = client.get(
            f"/api/v1/payments/{pay_data['reference']}"
        )

        assert detail_resp.status_code == 200

        detail_data = detail_resp.json()

        assert [
            h["to_state"]
            for h in detail_data["state_history"]
        ] == [
            "Initiated",
            "FundsHeld",
            "SentToBiller",
            "Completed",
        ]

        # 5. Support searches non-existent reference -> 404.
        not_found_resp = client.get(
            "/api/v1/payments/PAY-DOESNOTEXIST"
        )

        assert not_found_resp.status_code == 404

    finally:
        app.dependency_overrides.pop(
            get_payment_service,
            None,
        )