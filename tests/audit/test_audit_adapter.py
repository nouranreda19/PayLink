from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.modules.biller_catalog.models
import app.modules.payments.models  # noqa: F401
from app.modules.accounts_wallet.models import LedgerEntry
from app.modules.audit.models import AuditLog
from app.modules.audit.repo.audit_adapter import AuditAdapter
from app.shared.clock import FakeClock
from app.shared.database import Base
from app.shared.ports.audit_service import AuditActor, AuditEntityRef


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


def test_audit_adapter_records_amount_as_string(db_session):
    now = datetime(2026, 12, 10, 0, 0, 0, tzinfo=UTC)
    clock = FakeClock(now)
    adapter = AuditAdapter(db_session, clock)

    entity_id = uuid4()

    adapter.record(
        actor=AuditActor(
            actor_id="user-123",
            actor_role="customer",
        ),
        action="WALLET_CREDIT",
        entity_ref=AuditEntityRef(
            entity_type="wallet",
            entity_id=entity_id,
        ),
        amount=Decimal("250.50"),
        reason="Wallet top-up",
    )

    saved_log = db_session.query(AuditLog).one()

    assert saved_log.actor_id == "user-123"
    assert saved_log.action == "WALLET_CREDIT"
    assert saved_log.entity_id == str(entity_id)
    assert saved_log.metadata_json == {"amount": "250.50"}
    assert saved_log.created_at.replace(tzinfo=UTC) == now


def test_audit_adapter_records_metadata_without_amount(db_session):
    clock = FakeClock()
    adapter = AuditAdapter(db_session, clock)

    adapter.record(
        actor=AuditActor(
            actor_id="admin-123",
            actor_role="admin",
        ),
        action="USER_SUSPENDED",
        entity_ref=AuditEntityRef(
            entity_type="user",
            entity_id=uuid4(),
        ),
        amount=None,
        reason="Policy violation",
        metadata={"status": "suspended"},
    )

    saved_log = db_session.query(AuditLog).one()

    assert saved_log.metadata_json == {"status": "suspended"}
    assert saved_log.actor_role == "admin"
    assert saved_log.created_at.replace(tzinfo=UTC) == clock.now()

def test_audit_record_does_not_create_ledger_entry(db_session):
    clock = FakeClock()
    adapter = AuditAdapter(db_session, clock)

    ledger_count_before = db_session.query(LedgerEntry).count()

    adapter.record(
        actor=AuditActor(
            actor_id="user-123",
            actor_role="customer",
        ),
        action="WALLET_CREDIT",
        entity_ref=AuditEntityRef(
            entity_type="wallet",
            entity_id=uuid4(),
        ),
        amount=Decimal("500.00"),
        reason="Wallet top-up",
    )

    ledger_count_after = db_session.query(LedgerEntry).count()

    assert ledger_count_after == ledger_count_before
    assert db_session.query(AuditLog).count() == 1
