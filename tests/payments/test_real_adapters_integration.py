import hashlib
import hmac
import json
import os
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.modules.accounts_wallet.models import LedgerEntry, User, Wallet
from app.modules.accounts_wallet.repo.wallet_adapter import WalletAdapter
from app.modules.audit.repo.audit_adapter import AuditAdapter
from app.modules.biller_catalog.models import Biller, BillerService
from app.modules.biller_catalog.service import CatalogService
from app.modules.fees.service import FeeService
from app.modules.payments.fraud_adapter import ConfigFraudAdapter
from app.modules.payments.router import get_payment_service
from app.modules.payments.router import router as payments_router
from app.modules.payments.service import PaymentService
from app.shared.clock import Clock
from app.shared.config_service import ConfigService
from app.shared.database import Base
from app.shared.ports.biller_port import (
    BillerInquiryResult,
    BillerPayResult,
    BillerPayStatus,
)



os.environ.setdefault(
    "TOPUP_NET_CALLBACK_SECRET",
    "paylink-test-topupnet-secret",
)


def make_topupnet_signature(payload: dict) -> str:
    secret = os.environ["TOPUP_NET_CALLBACK_SECRET"]

    body = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
    )

    path = "/api/v1/payments/callbacks/TOPUP_NET"
    message = f"POST\n{path}\n{body}"

    return hmac.new(
        secret.encode("utf-8"),
        message.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()

# Ensure real ORM tables are registered on Base.metadata (not stub tables from unit tests)
for _real_model in (User, Wallet, LedgerEntry, Biller, BillerService):
    _tbl = _real_model.__table__
    if _tbl.name in Base.metadata.tables and Base.metadata.tables[_tbl.name] is not _tbl:
        Base.metadata.remove(Base.metadata.tables[_tbl.name])
    if _tbl.name not in Base.metadata.tables:
        Base.metadata._add_table(_tbl.name, _tbl.schema, _tbl)


class MutableClock(Clock):
    def __init__(self, current: datetime) -> None:
        self._current = current

    def now(self) -> datetime:
        return self._current

    def advance(self, delta: timedelta) -> None:
        self._current += delta


class StubGatewayBiller:
    def __init__(self, next_status: BillerPayStatus = BillerPayStatus.CONFIRMED) -> None:
        self.next_status = next_status

    def inquire(
        self, biller_code: str, service_code: str, input_fields: dict
    ) -> BillerInquiryResult:
        return BillerInquiryResult(bill_amount=Decimal("100.00"), raw_response={"ok": True})

    def pay(
        self,
        biller_code: str,
        service_code: str,
        payment_ref: str,
        amount: Decimal,
        input_fields: dict,
    ) -> BillerPayResult:
        if biller_code == "TOPUP_NET":
            return BillerPayResult(status=BillerPayStatus.ACCEPTED, biller_ref="TUN-999")
        return BillerPayResult(status=self.next_status, biller_ref="EXT-111")

    def query_status(self, biller_code: str, payment_ref: str) -> BillerPayResult:
        return BillerPayResult(status=self.next_status, biller_ref="EXT-111")


def _setup_env():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)

    SessionLocal = sessionmaker(bind=engine)
    db = SessionLocal()
    clock = MutableClock(datetime(2026, 5, 1, 12, 0, tzinfo=UTC))

    config_service = ConfigService(db)
    config_service.initialize_config(idempotency_retention_hours=24)

    user_id = str(uuid.uuid4())
    wallet_id = str(uuid.uuid4())
    biller_id = str(uuid.uuid4())
    service_id = str(uuid.uuid4())

    db.add(
        User(
            id=user_id,
            full_name="Test Customer",
            phone_number="01000000001",
            email="customer@example.com",
            password_hash="hashed",
            role="customer",
            verification_level="basic",
            status="active",
            created_at=clock.now(),
        )
    )
    db.add(
        Wallet(
            id=wallet_id,
            user_id=user_id,
            currency="EGP",
            created_at=clock.now(),
        )
    )
    db.add(
        LedgerEntry(
            id=str(uuid.uuid4()),
            wallet_id=wallet_id,
            entry_type="TOP_UP",
            available_delta=Decimal("20000.00"),
            held_delta=Decimal("0.00"),
            reason="Initial funding",
            created_at=clock.now(),
        )
    )
    db.add(
        Biller(
            id=biller_id,
            code="TOPUP_NET",
            name="TopUpNet",
            protocol="ASYNC_REST",
            fee_type="fixed",
            fixed_fee=Decimal("5.00"),
            commission_rate=Decimal("0.10"),
            is_active=True,
        )
    )
    db.add(
        BillerService(
            id=service_id,
            biller_id=biller_id,
            code="MOBILE_TOPUP",
            name="Mobile Top-Up",
            required_fields_schema={"required": ["phone_number"]},
            is_active=True,
        )
    )
    db.commit()
    return db, clock, config_service, user_id, biller_id, service_id


def test_real_adapters_end_to_end_topupnet_callback_and_limits() -> None:
    db, clock, config_service, user_id, biller_id, service_id = _setup_env()

    test_app = FastAPI()
    test_app.include_router(payments_router)

    def override_service() -> PaymentService:
        return PaymentService(
            db=db,
            clock=clock,
            wallet_port=WalletAdapter(db=db, clock=clock),
            biller_port=StubGatewayBiller(),
            catalog_port=CatalogService(db),
            fee_port=FeeService(db),
            fraud_port=ConfigFraudAdapter(db=db, clock=clock, config_service=config_service),
            audit_service=AuditAdapter(db, clock),
            config_service=config_service,
        )

    test_app.dependency_overrides[get_payment_service] = override_service
    try:
        client = TestClient(test_app)

        # 1. Exceeding max_single_payment (10000.00) is rejected by PaymentService limits
        resp_over = client.post(
            "/api/v1/payments/pay",
            headers={"Idempotency-Key": "e2e-over-limit"},
            json={
                "customer_id": user_id,
                "biller_id": biller_id,
                "service_id": service_id,
                "customer_inputs": {"phone_number": "01012345678"},
                "bill_amount": "15000.00",
                "total_amount": "15005.00",
            },
        )
        assert resp_over.status_code == 422

        # 2. Valid TopUpNet payment enters SentToBiller (async)
        resp_pay = client.post(
            "/api/v1/payments/pay",
            headers={"Idempotency-Key": "e2e-valid-topup"},
            json={
                "customer_id": user_id,
                "biller_id": biller_id,
                "service_id": service_id,
                "customer_inputs": {"phone_number": "01012345678"},
                "bill_amount": "100.00",
                "total_amount": "105.00",
            },
        )
        assert resp_pay.status_code == 201
        pay_data = resp_pay.json()
        assert pay_data["state"] == "SentToBiller"
        ref = pay_data["reference"]

        # 3. TopUpNet sends native "SUCCESS" callback -> transitions to Completed
        callback_data = {
            "payment_ref": ref,
            "status": "SUCCESS",
            "biller_ref": "TUN-CB-01",
        }
        resp_cb = client.post(
            "/api/v1/payments/callbacks/TOPUP_NET",
            json=callback_data,
            headers={
                "X-TopUpNet-Signature": make_topupnet_signature(callback_data)
            },
        )
        assert resp_cb.status_code == 200
        assert resp_cb.json()["state"] == "Completed"
    finally:
        engine = db.get_bind()
        db.close()
        engine.dispose()


def test_real_agent_commission_credit(monkeypatch) -> None:
    monkeypatch.setenv("AGENT_COMMISSION_RATE", "0.40")

    db, clock, config_service, user_id, biller_id, service_id = _setup_env()

    agent_id = str(uuid.uuid4())
    agent_wallet_id = str(uuid.uuid4())

    try:
        db.add(
            User(
                id=agent_id,
                full_name="Test Agent",
                phone_number="01000000002",
                email="agent@example.com",
                password_hash="hashed",
                role="agent",
                verification_level="basic",
                status="active",
                created_at=clock.now(),
            )
        )

        db.add(
            Wallet(
                id=agent_wallet_id,
                user_id=agent_id,
                currency="EGP",
                created_at=clock.now(),
            )
        )

        db.commit()

        test_app = FastAPI()
        test_app.include_router(payments_router)

        def override_service() -> PaymentService:
            return PaymentService(
                db=db,
                clock=clock,
                wallet_port=WalletAdapter(db=db, clock=clock),
                biller_port=StubGatewayBiller(),
                catalog_port=CatalogService(db),
                fee_port=FeeService(db),
                fraud_port=ConfigFraudAdapter(
                    db=db,
                    clock=clock,
                    config_service=config_service,
                ),
                audit_service=AuditAdapter(db, clock),
                config_service=config_service,
            )

        test_app.dependency_overrides[get_payment_service] = (
            override_service
        )

        client = TestClient(test_app)

        def agent_balance():
            entries = (
                db.query(LedgerEntry)
                .filter(LedgerEntry.wallet_id == agent_wallet_id)
                .all()
            )

            return sum(
                (entry.available_delta for entry in entries),
                Decimal("0.00"),
            )

        response = client.post(
            "/api/v1/payments/pay",
            headers={"Idempotency-Key": "real-agent-commission"},
            json={
                "customer_id": user_id,
                "biller_id": biller_id,
                "service_id": service_id,
                "customer_inputs": {
                    "phone_number": "01012345678"
                },
                "bill_amount": "100.00",
                "total_amount": "105.00",
                "agent_id": agent_id,
            },
        )

        assert response.status_code == 201

        payment = response.json()

        assert payment["state"] == "SentToBiller"
        assert agent_balance() == Decimal("0.00")

        callback_data = {
            "payment_ref": payment["reference"],
            "status": "SUCCESS",
            "biller_ref": "TUN-COMMISSION-01",
        }

        response = client.post(
            "/api/v1/payments/callbacks/TOPUP_NET",
            json=callback_data,
            headers={
                "X-TopUpNet-Signature": make_topupnet_signature(callback_data)
            },
        )

        assert response.status_code == 200
        assert response.json()["state"] == "Completed"
        assert agent_balance() == Decimal("2.00")

        response = client.post(
            "/api/v1/payments/callbacks/TOPUP_NET",
            json=callback_data,
            headers={
                "X-TopUpNet-Signature": make_topupnet_signature(callback_data)
            },
        )

        assert response.status_code == 200
        assert agent_balance() == Decimal("2.00")

    finally:
        engine = db.get_bind()
        db.close()
        engine.dispose()


@pytest.mark.parametrize("confirmed", [True, False])
def test_real_settlement_resolution(confirmed: bool, monkeypatch) -> None:
    from app.modules.payments.commands import (
        ExpireCallbackDeadlineCommand,
        ResolveSettlementPaymentCommand,
    )
    from app.modules.payments.models import Payment

    monkeypatch.setenv("AGENT_COMMISSION_RATE", "0.40")

    db, clock, config_service, user_id, biller_id, service_id = (
        _setup_env()
    )

    agent_id = str(uuid.uuid4())
    agent_wallet_id = str(uuid.uuid4())

    try:
        db.add(
            User(
                id=agent_id,
                full_name="Test Agent",
                phone_number="01000000002",
                email="agent@example.com",
                password_hash="hashed",
                role="agent",
                verification_level="basic",
                status="active",
                created_at=clock.now(),
            )
        )

        db.add(
            Wallet(
                id=agent_wallet_id,
                user_id=agent_id,
                currency="EGP",
                created_at=clock.now(),
            )
        )

        db.commit()

        service = PaymentService(
            db=db,
            clock=clock,
            wallet_port=WalletAdapter(db=db, clock=clock),
            biller_port=StubGatewayBiller(),
            catalog_port=CatalogService(db),
            fee_port=FeeService(db),
            fraud_port=ConfigFraudAdapter(
                db=db,
                clock=clock,
                config_service=config_service,
            ),
            audit_service=AuditAdapter(db, clock),
            config_service=config_service,
        )

        test_app = FastAPI()
        test_app.include_router(payments_router)

        def override_service():
            return service

        test_app.dependency_overrides[get_payment_service] = (
            override_service
        )

        client = TestClient(test_app)

        wallet = (
            db.query(Wallet)
            .filter(Wallet.user_id == user_id)
            .one()
        )

        def balances():
            entries = (
                db.query(LedgerEntry)
                .filter(LedgerEntry.wallet_id == wallet.id)
                .all()
            )

            available = sum(
                (entry.available_delta for entry in entries),
                Decimal("0.00"),
            )

            held = sum(
                (entry.held_delta for entry in entries),
                Decimal("0.00"),
            )

            return available, held

        def agent_balance():
            entries = (
                db.query(LedgerEntry)
                .filter(LedgerEntry.wallet_id == agent_wallet_id)
                .all()
            )

            return sum(
                (entry.available_delta for entry in entries),
                Decimal("0.00"),
            )

        assert balances() == (
            Decimal("20000.00"),
            Decimal("0.00"),
        )

        assert agent_balance() == Decimal("0.00")

        response = client.post(
            "/api/v1/payments/pay",
            headers={"Idempotency-Key": "settlement-resolution"},
            json={
                "customer_id": user_id,
                "biller_id": biller_id,
                "service_id": service_id,
                "customer_inputs": {
                    "phone_number": "01012345678"
                },
                "bill_amount": "100.00",
                "total_amount": "105.00",
                "agent_id": agent_id,
            },
        )

        assert response.status_code == 201
        assert response.json()["state"] == "SentToBiller"

        payment_ref = response.json()["reference"]

        assert balances() == (
            Decimal("19895.00"),
            Decimal("105.00"),
        )

        assert agent_balance() == Decimal("0.00")

        clock.advance(
            service.get_callback_timeout()
            + timedelta(seconds=1)
        )

        ExpireCallbackDeadlineCommand(
            service,
            payment_ref,
        ).execute()

        payment = (
            db.query(Payment)
            .filter(Payment.reference == payment_ref)
            .one()
        )

        assert payment.state == "Unknown"
        assert agent_balance() == Decimal("0.00")

        command = ResolveSettlementPaymentCommand(
            service=service,
            payment_ref=payment_ref,
            confirmed=confirmed,
        )

        command.execute()

        db.refresh(payment)

        if confirmed:
            assert payment.state == "Completed"

            expected_balances = (
                Decimal("19895.00"),
                Decimal("0.00"),
            )

            expected_commission = Decimal("2.00")

        else:
            assert payment.state == "Refunded"

            expected_balances = (
                Decimal("20000.00"),
                Decimal("0.00"),
            )

            expected_commission = Decimal("0.00")

        assert balances() == expected_balances
        assert agent_balance() == expected_commission

        entry_count = db.query(LedgerEntry).count()

        # Repeated resolution must not duplicate funds or commission.
        command.execute()

        assert balances() == expected_balances
        assert agent_balance() == expected_commission
        assert db.query(LedgerEntry).count() == entry_count

    finally:
        engine = db.get_bind()
        db.close()
        engine.dispose()