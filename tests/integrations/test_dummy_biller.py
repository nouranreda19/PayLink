
from decimal import Decimal

from app.integrations.billers.dummy import DummyBillerAdapter
from app.integrations.billers.factory import BillerFactory
from app.shared.ports.biller_port import BillerPayStatus


def test_factory_creates_dummy_biller():
    adapter = BillerFactory.create("DUMMY_CO")
    assert isinstance(adapter, DummyBillerAdapter)


def test_factory_accepts_lowercase_dummy_biller_code():
    adapter = BillerFactory.create("dummy_co")
    assert isinstance(adapter, DummyBillerAdapter)


def test_dummy_biller_inquiry_returns_bill_amount():
    adapter = BillerFactory.create("DUMMY_CO")

    result = adapter.inquire(
        "DUMMY_CO",
        "TEST_SERVICE",
        {"account_number": "123456"},
    )

    assert result.bill_amount == Decimal("100.00")


def test_dummy_biller_payment_is_confirmed():
    adapter = DummyBillerAdapter()

    result = adapter.pay(
        "DUMMY_CO",
        "TEST_SERVICE",
        "PAY-DUMMY-001",
        Decimal("100.00"),
        {"account_number": "123456"},
    )

    assert result.status == BillerPayStatus.CONFIRMED
    assert result.biller_ref == "DUMMY-PAY-DUMMY-001"


def test_dummy_biller_status_returns_confirmed_payment():
    adapter = DummyBillerAdapter()

    adapter.pay(
        "DUMMY_CO",
        "TEST_SERVICE",
        "PAY-DUMMY-001",
        Decimal("100.00"),
        {"account_number": "123456"},
    )

    result = adapter.query_status("DUMMY_CO", "PAY-DUMMY-001")

    assert result.status == BillerPayStatus.CONFIRMED


def test_dummy_biller_unknown_payment_is_refused():
    adapter = DummyBillerAdapter()

    result = adapter.query_status("DUMMY_CO", "UNKNOWN-001")

    assert result.status == BillerPayStatus.REFUSED


def test_dummy_biller_rejects_non_positive_amount():
    adapter = DummyBillerAdapter()

    result = adapter.pay(
        "DUMMY_CO",
        "TEST_SERVICE",
        "PAY-DUMMY-002",
        Decimal(0),
        {"account_number": "123456"},
    )

    assert result.status == BillerPayStatus.REFUSED
