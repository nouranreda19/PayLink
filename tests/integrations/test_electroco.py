
from decimal import Decimal
from unittest.mock import Mock

import pytest

from app.integrations.billers.electroco import ElectroCoAdapter
from app.shared.ports.biller_port import BillerPayStatus


def test_electroco_inquiry_success():
    # Arrange
    fake_response = Mock()
    fake_response.status_code = 200
    fake_response.json.return_value = {
        "meter_number": "123456",
        "bill_amount": "250.00",
        "status": "FOUND",
    }

    adapter = ElectroCoAdapter()

    import app.integrations.billers.electroco as electroco_module

    original_post = electroco_module.httpx.post
    electroco_module.httpx.post = Mock(return_value=fake_response)

    try:
        result = adapter.inquire(
            biller_code="ELECTRO_CO",
            service_code="POSTPAID",
            input_fields={"meter_number": "123456"},
        )
    finally:
        electroco_module.httpx.post = original_post

    # Assert
    assert result.bill_amount == Decimal("250.00")
    assert result.raw_response["status"] == "FOUND"


def test_electroco_payment_success():
    fake_response = Mock()
    fake_response.status_code = 200
    fake_response.json.return_value = {
        "payment_ref": "PAY-TEST-003",
        "biller_ref": "ECO-PAY-TEST-003",
        "amount": "250.00",
        "status": "CONFIRMED",
    }

    adapter = ElectroCoAdapter()

    import app.integrations.billers.electroco as electroco_module

    original_post = electroco_module.httpx.post
    electroco_module.httpx.post = Mock(return_value=fake_response)

    try:
        result = adapter.pay(
            biller_code="ELECTRO_CO",
            service_code="POSTPAID",
            payment_ref="PAY-TEST-003",
            amount=Decimal("250.00"),
            input_fields={"meter_number": "123456"},
        )
    finally:
        electroco_module.httpx.post = original_post

    assert result.status == BillerPayStatus.CONFIRMED
    assert result.biller_ref == "ECO-PAY-TEST-003"


def test_electroco_payment_timeout():
    import httpx

    import app.integrations.billers.electroco as electroco_module

    adapter = ElectroCoAdapter()
    original_post = electroco_module.httpx.post

    def raise_timeout(*args, **kwargs):
        raise httpx.TimeoutException("Request timed out")

    electroco_module.httpx.post = raise_timeout

    try:
        result = adapter.pay(
            biller_code="ELECTRO_CO",
            service_code="POSTPAID",
            payment_ref="PAY-TEST-004",
            amount=Decimal("250.00"),
            input_fields={"meter_number": "123456"},
        )
    finally:
        electroco_module.httpx.post = original_post

    assert result.status == BillerPayStatus.TIMEOUT
    assert "outcome is unknown" in result.reason


def test_electroco_payment_server_error():
    fake_response = Mock()
    fake_response.status_code = 500
    fake_response.text = "Internal Server Error"

    adapter = ElectroCoAdapter()

    import app.integrations.billers.electroco as electroco_module

    original_post = electroco_module.httpx.post
    electroco_module.httpx.post = Mock(return_value=fake_response)

    try:
        result = adapter.pay(
            biller_code="ELECTRO_CO",
            service_code="POSTPAID",
            payment_ref="PAY-TEST-005",
            amount=Decimal("250.00"),
            input_fields={"meter_number": "123456"},
        )
    finally:
        electroco_module.httpx.post = original_post

    assert result.status == BillerPayStatus.TIMEOUT
    assert "unknown" in result.reason
    assert result.raw_response["body"] == "Internal Server Error"


def test_electroco_query_status_success():
    fake_response = Mock()
    fake_response.status_code = 200
    fake_response.json.return_value = {
        "payment_ref": "PAY-TEST-006",
        "biller_ref": "ECO-PAY-TEST-006",
        "amount": "250.00",
        "status": "CONFIRMED",
    }

    adapter = ElectroCoAdapter()

    import app.integrations.billers.electroco as electroco_module

    original_get = electroco_module.httpx.get
    electroco_module.httpx.get = Mock(return_value=fake_response)

    try:
        result = adapter.query_status(
            biller_code="ELECTRO_CO",
            payment_ref="PAY-TEST-006",
        )
    finally:
        electroco_module.httpx.get = original_get

    assert result.status == BillerPayStatus.CONFIRMED
    assert result.biller_ref == "ECO-PAY-TEST-006"


def test_electroco_query_status_not_found():
    fake_response = Mock()
    fake_response.status_code = 404
    fake_response.text = '{"detail":"Payment not found"}'

    adapter = ElectroCoAdapter()

    import app.integrations.billers.electroco as electroco_module

    original_get = electroco_module.httpx.get
    electroco_module.httpx.get = Mock(return_value=fake_response)

    try:
        result = adapter.query_status(
            biller_code="ELECTRO_CO",
            payment_ref="PAY-UNKNOWN-001",
        )
    finally:
        electroco_module.httpx.get = original_get

    assert result.status == BillerPayStatus.TIMEOUT
    assert "outcome is still unknown" in result.reason


def test_electroco_inquiry_missing_meter_number():
    adapter = ElectroCoAdapter()

    with pytest.raises(ValueError, match="meter_number"):
        adapter.inquire(
            biller_code="ELECTRO_CO",
            service_code="POSTPAID",
            input_fields={},
        )


def test_electroco_payment_missing_meter_number():
    adapter = ElectroCoAdapter()

    with pytest.raises(ValueError, match="meter_number"):
        adapter.pay(
            biller_code="ELECTRO_CO",
            service_code="POSTPAID",
            payment_ref="PAY-TEST-007",
            amount=Decimal("250.00"),
            input_fields={},
        )
