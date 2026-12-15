"""PayLink End-to-End Demo Script.

Demonstrates:
1. Customer & Agent onboarding with initial wallet funding
2. Bill inquiry & Agent-assisted payment with 40% fee commission
3. Event-driven message publishing (RabbitMQ topic exchange contract)
4. Async webhook timeout (300s -> Unknown) & late/duplicate/conflicting callbacks
5. Simultaneous payment concurrency guard (Hard case #4)
6. Support search & full state/callback trace (US-20)
"""

from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
import json
import os
import threading
from uuid import UUID

os.environ.setdefault("JWT_SECRET_KEY", "demo-secret-key-for-paylink-e2e")
os.environ.setdefault("AGENT_COMMISSION_RATE", "0.40")

from fastapi.testclient import TestClient

from app.main import app
from app.modules.accounts_wallet.models import User, Wallet
from app.modules.accounts_wallet.repo.wallet_adapter import WalletAdapter
from app.modules.audit.repo.audit_adapter import AuditAdapter
from app.modules.biller_catalog.models import Biller, BillerService
from app.modules.biller_catalog.service import CatalogService
from app.modules.fees.service import FeeService
from app.modules.payments.commands import (
    HandleBillerCallbackCommand,
    PaymentCommandInvoker,
)
from app.modules.payments.fraud_adapter import ConfigFraudAdapter
from app.modules.payments.router import get_payment_service
from app.modules.payments.schemas import PayBillRequest
from app.modules.payments.service import PaymentService
from app.shared.clock import FakeClock
from app.shared.config_service import ConfigService
from app.shared.database import Base, SessionLocal, engine
from app.shared.ports.audit_service import AuditActor
from app.shared.ports.biller_port import BillerPayStatus
from tests.payments.fakes import FakeBillerPort
from app.shared.ports.event_publisher_port import NoOpEventPublisher


def banner(title: str) -> None:
    print(f"\n{'=' * 72}\n{title}\n{'=' * 72}")


def main() -> None:
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)

    db = SessionLocal()
    clock = FakeClock()
    config_service = ConfigService(db)
    config_service.initialize_config(idempotency_retention_hours=24)

    cust_id = UUID("11111111-1111-1111-1111-111111111111")
    agent_id = UUID("55555555-5555-5555-5555-555555555555")
    biller_id = UUID("22222222-2222-2222-2222-222222222222")
    service_id = UUID("33333333-3333-3333-3333-333333333333")
    cust_wallet_id = UUID("aaaa1111-1111-1111-1111-111111111111")
    agent_wallet_id = UUID("bbbb2222-2222-2222-2222-222222222222")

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
    db.add(Wallet(id=str(cust_wallet_id), user_id=str(cust_id), currency="EGP", created_at=clock.now()))
    db.add(Wallet(id=str(agent_wallet_id), user_id=str(agent_id), currency="EGP", created_at=clock.now()))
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

    wallet = WalletAdapter(db=db, clock=clock)
    wallet.credit(
        wallet_id=cust_wallet_id,
        amount=Decimal("600.00"),
        reason="Demo initial deposit",
        entry_type="TOP_UP",
        actor=AuditActor(actor_id=str(cust_id), actor_role="CUSTOMER"),
    )
    db.commit()

    biller = FakeBillerPort()
    biller.next_inquiry_amount = Decimal("200.00")
    biller.next_pay_status = BillerPayStatus.CONFIRMED
    publisher = NoOpEventPublisher()
    service = PaymentService(
        db=db,
        clock=clock,
        wallet_port=wallet,
        biller_port=biller,
        catalog_port=CatalogService(db),
        fee_port=FeeService(db),
        fraud_port=ConfigFraudAdapter(db=db, clock=clock, config_service=config_service),
        audit_service=AuditAdapter(db, clock),
        config_service=config_service,
        event_publisher=publisher,
    )

    app.dependency_overrides[get_payment_service] = lambda: service
    client = TestClient(app)

    try:
        banner("STEP 1: Bill Inquiry & Agent Payment (US-15, US-17)")
        inq = client.post(
            "/api/v1/payments/inquire",
            json={
                "customer_id": str(cust_id),
                "biller_id": str(biller_id),
                "service_id": str(service_id),
                "input_fields": {"phone_number": "01099998888"},
            },
        ).json()
        print("Inquiry Quote:", json.dumps(inq, indent=2))

        pay = client.post(
            "/api/v1/payments/pay",
            headers={"Idempotency-Key": "demo-step-1"},
            json={
                "customer_id": str(cust_id),
                "agent_id": str(agent_id),
                "biller_id": str(biller_id),
                "service_id": str(service_id),
                "customer_inputs": {"phone_number": "01099998888"},
                "bill_amount": "200.00",
                "total_amount": "203.00",
            },
        ).json()
        print("Payment Result:", json.dumps(pay, indent=2))
        print("Customer Balance:", wallet.get_balances(cust_wallet_id))
        print("Agent Commission Balance:", wallet.get_balances(agent_wallet_id))

        banner("STEP 2: Broker Event Emitted (payment.events)")
        rk, payload = publisher.events[-1]
        print(f"Routing Key: {rk}")
        print("Payload:", json.dumps(payload, indent=2))

        banner("STEP 3: Async Webhook Timeout (300s -> Unknown) & Late Callback Race (Hard Case #2)")
        biller.next_pay_status = BillerPayStatus.ACCEPTED
        async_pay = service.pay_bill(
            idempotency_key="demo-step-3",
            req=PayBillRequest(
                customer_id=str(cust_id),
                biller_id=str(biller_id),
                service_id=str(service_id),
                customer_inputs={"phone_number": "01099998888"},
                bill_amount=Decimal("100.00"),
                total_amount=Decimal("101.50"),
            ),
        )
        print("Initial async state:", async_pay.state)
        clock.advance(seconds=301)
        PaymentCommandInvoker(service).run_due_tasks()
        print("After 301s with no callback:", service.get_payment_detail(async_pay.reference).state)

        HandleBillerCallbackCommand(
            service=service,
            payment_ref=async_pay.reference,
            status=BillerPayStatus.CONFIRMED,
            external_ref="LATE-CB-01",
            payload_json={"status": "CONFIRMED"},
        ).execute()
        HandleBillerCallbackCommand(
            service=service,
            payment_ref=async_pay.reference,
            status=BillerPayStatus.REFUSED,
            external_ref="CONFLICT-CB-02",
            payload_json={"status": "REFUSED"},
            reason="Contradictory late webhook",
        ).execute()
        async_detail = service.get_payment_detail(async_pay.reference)
        print("After late confirmation + conflicting callback:")
        print(f"  Final State: {async_detail.state} | Conflicting Flag: {async_detail.has_conflicting_callback}")

        banner("STEP 4: Simultaneous Payments Concurrency Guard (Hard Case #4)")
        # Customer currently has 600 - 203 - 101.50 = 295.50 EGP available
        barrier = threading.Barrier(2)
        concurrent_states = []

        def worker(idx: int) -> None:
            local_db = SessionLocal()
            try:
                cfg = ConfigService(local_db)
                local_svc = PaymentService(
                    db=local_db,
                    clock=clock,
                    wallet_port=WalletAdapter(db=local_db, clock=clock),
                    biller_port=biller,
                    catalog_port=CatalogService(local_db),
                    fee_port=FeeService(local_db),
                    fraud_port=ConfigFraudAdapter(db=local_db, clock=clock, config_service=cfg),
                    audit_service=AuditAdapter(local_db, clock),
                    config_service=cfg,
                    event_publisher=publisher,
                )
                barrier.wait(timeout=5)
                res = local_svc.pay_bill(
                    idempotency_key=f"demo-concurrent-{idx}",
                    req=PayBillRequest(
                        customer_id=str(cust_id),
                        biller_id=str(biller_id),
                        service_id=str(service_id),
                        customer_inputs={"phone_number": "01099998888"},
                        bill_amount=Decimal("200.00"),
                        total_amount=Decimal("203.00"),
                    ),
                )
                concurrent_states.append(res.state)
            finally:
                local_db.close()

        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(worker, 1)
            f2 = pool.submit(worker, 2)
            f1.result()
            f2.result()

        print("Two 203.00 EGP requests fired simultaneously against 295.50 EGP balance ->", sorted(concurrent_states))
        print("Remaining Customer Balance:", wallet.get_balances(cust_wallet_id))

        banner("STEP 5: Support Search & Trace Lookup (US-20)")
        search_res = client.get("/api/v1/payments/search", params={"customer_id": str(cust_id)}).json()
        print(f"Total payments found for customer: {search_res['total']}")
        for item in search_res["items"]:
            print(f"  - {item['reference']} | state={item['state']} | total={item['total_amount']} | created={item['created_at']}")
    finally:
        app.dependency_overrides.pop(get_payment_service, None)
        db.close()


if __name__ == "__main__":
    main()
