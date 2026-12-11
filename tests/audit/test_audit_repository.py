from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.modules.biller_catalog.models
import app.modules.payments.models  # noqa: F401
from app.modules.audit.models import AuditLog
from app.modules.audit.repo.audit_repository import AuditRepository
from app.shared.database import Base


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


def test_add_audit_log_saves_record(db_session):
    repository = AuditRepository(db_session)

    entity_id = uuid4()
    now = datetime.now(UTC)
    metadata = {"amount": "250.00"}

    audit_log = repository.add_audit_log(
        actor_id="user-123",
        actor_role="customer",
        action="WALLET_CREDIT",
        entity_type="wallet",
        entity_id=entity_id,
        reason="Wallet top-up",
        metadata=metadata,
        created_at=now,
    )

    saved_log = db_session.query(AuditLog).filter_by(
        id=audit_log.id
    ).one()

    assert saved_log.actor_id == "user-123"
    assert saved_log.actor_role == "customer"
    assert saved_log.action == "WALLET_CREDIT"
    assert saved_log.entity_type == "wallet"
    assert saved_log.entity_id == str(entity_id)
    assert saved_log.reason == "Wallet top-up"
    assert saved_log.metadata_json == metadata
    assert saved_log.created_at == now
    assert saved_log.id is not None
