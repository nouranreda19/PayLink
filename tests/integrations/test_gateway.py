
from unittest.mock import Mock

from app.integrations.billers.factory import BillerFactory
from app.integrations.billers.gateway import BillerGatewayAdapter


def test_gateway_routes_inquiry_to_electroco(monkeypatch):
    fake_adapter = Mock()
    fake_result = Mock()
    fake_adapter.inquire.return_value = fake_result

    monkeypatch.setattr(
        BillerFactory,
        "create",
        lambda self, biller_code: fake_adapter,
    )

    gateway = BillerGatewayAdapter()

    result = gateway.inquire(
        biller_code="ELECTRO_CO",
        service_code="POSTPAID",
        input_fields={"meter_number": "123456"},
    )

    assert result is fake_result
    fake_adapter.inquire.assert_called_once_with(
        biller_code="ELECTRO_CO",
        service_code="POSTPAID",
        input_fields={"meter_number": "123456"},
    )


def test_gateway_routes_payment_to_electroco(monkeypatch):
    fake_adapter = Mock()
    fake_result = Mock()
    fake_adapter.pay.return_value = fake_result

    monkeypatch.setattr(
        BillerFactory,
        "create",
        lambda self, biller_code: fake_adapter,
    )

    gateway = BillerGatewayAdapter()

    result = gateway.pay(
        biller_code="ELECTRO_CO",
        service_code="POSTPAID",
        payment_ref="PAY-TEST-001",
        amount=250.00,
        input_fields={"meter_number": "123456"},
    )

    assert result is fake_result
    fake_adapter.pay.assert_called_once_with(
        biller_code="ELECTRO_CO",
        service_code="POSTPAID",
        payment_ref="PAY-TEST-001",
        amount=250.00,
        input_fields={"meter_number": "123456"},
    )


def test_gateway_routes_status_query_to_electroco(monkeypatch):
    fake_adapter = Mock()
    fake_result = Mock()
    fake_adapter.query_status.return_value = fake_result

    monkeypatch.setattr(
        BillerFactory,
        "create",
        lambda self, biller_code: fake_adapter,
    )

    gateway = BillerGatewayAdapter()

    result = gateway.query_status(
        biller_code="ELECTRO_CO",
        payment_ref="PAY-TEST-001",
    )

    assert result is fake_result
    fake_adapter.query_status.assert_called_once_with(
        biller_code="ELECTRO_CO",
        payment_ref="PAY-TEST-001",
    )
