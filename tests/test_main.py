
from datetime import UTC, datetime
from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.modules.accounts_wallet.models
import app.modules.biller_catalog.models
import app.modules.notifications.models
import app.modules.payments.models
from app.main import app, build_payment_service
from app.modules.accounts_wallet.models import User
from app.modules.payments.models import Payment
from app.shared.database import Base, get_db

client = TestClient(app)


def test_home():
    response = client.get("/")

    assert response.status_code == 200
    assert response.json() == {"message": "Welcome to PayLink"}


def test_payments_routes_mounted():
    paths = set(app.openapi()["paths"].keys())

    assert "/api/v1/payments/inquire" in paths
    assert "/api/v1/payments/pay" in paths
    assert "/api/v1/payments/callbacks/{biller_code}" in paths
    assert "/api/v1/payments/tasks/run-due" in paths
    assert "/api/v1/payments/{reference}" in paths


def test_build_payment_service_publishes_through_rabbitmq_port(monkeypatch):
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)

    session_factory = sessionmaker(bind=engine)
    db = session_factory()

    class RecordingPublisher:
        def __init__(self):
            self.events = []

        def publish(self, routing_key, payload):
            self.events.append((routing_key, payload))

    publisher = RecordingPublisher()
    monkeypatch.setattr(
        "app.modules.payments.factory.RabbitMQEventPublisher",
        lambda: publisher,
    )

    try:
        now = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)

        user = User(
            id="user-1",
            full_name="Test Customer",
            phone_number="+201000000000",
            email="customer@test.com",
            password_hash="test-hash",
            role="CUSTOMER",
            status="ACTIVE",
            created_at=now,
        )

        payment = Payment(
            id="payment-1",
            reference="PAY-123",
            idempotency_key="idem-123",
            request_hash="test-hash",
            customer_id="user-1",
            agent_id=None,
            biller_id="biller-1",
            service_id="service-1",
            customer_inputs={},
            bill_amount=Decimal("100.00"),
            service_fee=Decimal("2.50"),
            total_amount=Decimal("102.50"),
            agent_commission=Decimal("0.00"),
            state="Completed",
            created_at=now,
            updated_at=now,
        )

        db.add_all([user, payment])
        db.commit()

        payment_service = build_payment_service(db=db)

        assert payment_service.event_publisher is publisher

        payment_service._publish_event("payment.completed", payment)

        assert len(publisher.events) == 1

        routing_key, payload = publisher.events[0]

        assert routing_key == "payment.completed"
        assert payload["event_type"] == "payment.completed"
        assert payload["notification_event_type"] == "PaymentCompleted"
        assert payload["payment_id"] == "payment-1"
        assert payload["user_id"] == "user-1"
        assert payload["payment_reference"] == "PAY-123"
        assert payload["event_id"]

    finally:
        db.close()
        engine.dispose()


def test_health_database_connected():
    engine = create_engine("sqlite:///:memory:")
    session_factory = sessionmaker(bind=engine)

    def override_get_db():
        db = session_factory()

        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db

    try:
        response = client.get("/health")

        assert response.status_code == 200
        assert response.json() == {
            "status": "ok",
            "database": "connected",
        }

    finally:
        app.dependency_overrides.pop(get_db, None)
        engine.dispose()
