from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.modules.accounts_wallet.models import User
from app.modules.biller_catalog.models import Biller, BillerService
from app.modules.payments.models import Payment, PaymentStateHistory
from app.modules.reporting.repository import DailyTotalsRepository

START = datetime(2026, 12, 14, 22, 0, tzinfo=UTC)
END = datetime(2026, 12, 15, 22, 0, tzinfo=UTC)
DURING_DAY = datetime(2026, 12, 15, 10, 0, tzinfo=UTC)

@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")

    User.__table__.create(engine)
    Biller.__table__.create(engine)
    BillerService.__table__.create(engine)
    Payment.__table__.create(engine)
    PaymentStateHistory.__table__.create(engine)

    with Session(engine) as session:
        yield session

    engine.dispose()


def create_biller(db, code="AQUA_CO", name="AquaCo"):
    biller = Biller(
        id=str(uuid4()),
        code=code,
        name=name,
        protocol="REST",
        is_active=True,
        fee_type="fixed",
        fixed_fee=Decimal("2.50"),
        commission_rate=Decimal("0.40"),
    )

    db.add(biller)
    db.flush()

    return biller


def add_transition(db, payment, state, changed_at):
    db.add(
        PaymentStateHistory(
            id=str(uuid4()),
            payment_id=payment.id,
            from_state="SentToBiller",
            to_state=state,
            reason="Test transition",
            triggered_by="SYSTEM",
            changed_at=changed_at,
        )
    )


def create_payment(
    db,
    biller,
    state="Completed",
    amount="100.00",
    fee="2.50",
    commission="0.00",
    changed_at=DURING_DAY,
    created_at=DURING_DAY,
):
    payment = Payment(
        id=str(uuid4()),
        reference=f"PAY-{uuid4().hex}",
        idempotency_key=str(uuid4()),
        request_hash=uuid4().hex,
        customer_id=str(uuid4()),
        agent_id=(
            str(uuid4())
            if Decimal(commission) > 0
            else None
        ),
        biller_id=biller.id,
        service_id=str(uuid4()),
        customer_inputs={},
        bill_amount=Decimal(amount),
        service_fee=Decimal(fee),
        total_amount=Decimal(amount) + Decimal(fee),
        agent_commission=Decimal(commission),
        state=state,
        created_at=created_at,
        updated_at=changed_at,
    )

    db.add(payment)
    db.flush()

    if state == "Refunded":
        add_transition(db, payment, "Failed", changed_at)

    add_transition(db, payment, state, changed_at)

    db.commit()

    return payment


def test_completed_payment_totals(db):
    biller = create_biller(db)

    create_payment(
        db, biller, amount="100.00", commission="1.00"
    )

    create_payment(db, biller, amount="200.00")

    repository = DailyTotalsRepository(db)
    totals = repository.get_completed_totals(START, END)

    assert totals["payment_count"] == 2
    assert totals["payment_amount"] == Decimal("300.00")
    assert totals["fees_earned"] == Decimal("5.00")
    assert totals["commissions_paid"] == Decimal("1.00")


@pytest.mark.parametrize(
    "state",
    ["Failed", "Refunded", "Rejected", "Unknown", "SentToBiller"],
)
def test_non_completed_payments_are_excluded(db, state):
    biller = create_biller(db)

    create_payment(
        db,
        biller,
        state=state,
        commission="1.00",
    )

    repository = DailyTotalsRepository(db)
    totals = repository.get_completed_totals(START, END)

    assert totals["payment_count"] == 0
    assert totals["payment_amount"] == Decimal("0.00")
    assert totals["fees_earned"] == Decimal("0.00")
    assert totals["commissions_paid"] == Decimal("0.00")


def test_failures_grouped_by_biller(db):
    aqua = create_biller(db)

    electro = create_biller(
        db,
        code="ELECTRO_CO",
        name="ElectroCo",
    )

    create_payment(db, aqua, state="Failed")
    create_payment(db, aqua, state="Refunded")
    create_payment(db, electro, state="Failed")

    repository = DailyTotalsRepository(db)
    failures = repository.get_failures_by_biller(START, END)

    counts = {
        item["biller_code"]: item["failure_count"]
        for item in failures
    }

    assert counts == {
        "AQUA_CO": 2,
        "ELECTRO_CO": 1,
    }


def test_rejected_and_unknown_are_not_biller_failures(db):
    biller = create_biller(db)

    create_payment(db, biller, state="Rejected")
    create_payment(db, biller, state="Unknown")

    repository = DailyTotalsRepository(db)

    failures = repository.get_failures_by_biller(START, END)

    assert sum(item["failure_count"] for item in failures) == 0


def test_empty_day_returns_zero_totals(db):
    repository = DailyTotalsRepository(db)

    totals = repository.get_completed_totals(START, END)

    assert totals["payment_count"] == 0
    assert totals["payment_amount"] == Decimal("0.00")
    assert totals["fees_earned"] == Decimal("0.00")
    assert totals["commissions_paid"] == Decimal("0.00")

    assert repository.get_failures_by_biller(START, END) == []


def test_report_uses_completion_time_not_creation_time(db):
    biller = create_biller(db)

    create_payment(
        db,
        biller,
        created_at=datetime(2026, 12, 14, 10, tzinfo=UTC),
        changed_at=DURING_DAY,
    )

    repository = DailyTotalsRepository(db)

    totals = repository.get_completed_totals(START, END)

    assert totals["payment_count"] == 1


def test_cairo_day_boundaries(db):
    biller = create_biller(db)

    create_payment(db, biller, changed_at=START)
    create_payment(db, biller, changed_at=END)

    create_payment(
        db,
        biller,
        changed_at=datetime(2026, 12, 14, 21, 59, tzinfo=UTC),
    )

    repository = DailyTotalsRepository(db)

    totals = repository.get_completed_totals(START, END)

    assert totals["payment_count"] == 1


def test_duplicate_completion_history_is_counted_once(db):
    biller = create_biller(db)
    payment = create_payment(db, biller)

    add_transition(db, payment, "Completed", DURING_DAY)
    db.commit()

    repository = DailyTotalsRepository(db)

    totals = repository.get_completed_totals(START, END)

    assert totals["payment_count"] == 1
    assert totals["fees_earned"] == Decimal("2.50")


def test_duplicate_failure_history_is_counted_once(db):
    biller = create_biller(db)
    payment = create_payment(db, biller, state="Failed")

    add_transition(db, payment, "Failed", DURING_DAY)
    db.commit()

    repository = DailyTotalsRepository(db)

    failures = repository.get_failures_by_biller(START, END)

    assert failures[0]["failure_count"] == 1
