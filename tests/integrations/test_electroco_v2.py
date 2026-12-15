
import hashlib
import hmac
import json
from decimal import Decimal
from unittest.mock import Mock

import pytest

from app.integrations.billers.electroco_v2 import ElectroCoV2Adapter
from app.shared.ports.biller_port import BillerPayStatus

SECRET = "test-electroco-secret"


def expected_signature(method, path, payload):
    body = (
        json.dumps(payload, separators=(",", ":"), sort_keys=True)
        if payload
        else ""
    )
    message = f"{method}\n{path}\n{body}".encode()
    return hmac.new(
        SECRET.encode(), message, hashlib.sha256
    ).hexdigest()


def test_v2_payment_converts_egp_to_piasters_and_signs_request(monkeypatch):
    import app.integrations.billers.electroco_v2 as module

    fake_response = Mock()
    fake_response.status_code = 200
    fake_response.json.return_value = {
        "client_reference": "PAY-V2-001",
        "provider_reference": "ECO-V2-001",
        "payment_status": "CONFIRMED",
    }

    mock_post = Mock(return_value=fake_response)
    monkeypatch.setattr(module.httpx, "post", mock_post)
    monkeypatch.setenv("ELECTROCO_V2_SIGNING_SECRET", SECRET)

    adapter = ElectroCoV2Adapter()

    result = adapter.pay(
        biller_code="ELECTRO_CO",
        service_code="POSTPAID",
        payment_ref="PAY-V2-001",
        amount=Decimal("250.00"),
        input_fields={"meter_number": "123456"},
    )

    _args, kwargs = mock_post.call_args
    payload = kwargs["json"]

    assert payload == {
        "client_reference": "PAY-V2-001",
        "account_number": "123456",
        "amount_piasters": 25000,
    }
    assert kwargs["headers"]["X-ElectroCo-Signature"] == (
        expected_signature("POST", "/v2/pay", payload)
    )
    assert result.status == BillerPayStatus.CONFIRMED
    assert result.biller_ref == "ECO-V2-001"


def test_v2_inquiry_converts_piasters_to_egp(monkeypatch):
    import app.integrations.billers.electroco_v2 as module

    fake_response = Mock()
    fake_response.status_code = 200
    fake_response.json.return_value = {
        "account_number": "123456",
        "due_amount_piasters": 25000,
        "payment_status": "FOUND",
    }

    mock_post = Mock(return_value=fake_response)
    monkeypatch.setattr(module.httpx, "post", mock_post)
    monkeypatch.setenv("ELECTROCO_V2_SIGNING_SECRET", SECRET)

    adapter = ElectroCoV2Adapter()
    result = adapter.inquire(
        biller_code="ELECTRO_CO",
        service_code="POSTPAID",
        input_fields={"meter_number": "123456"},
    )

    assert result.bill_amount == Decimal("250.00")

    _args, kwargs = mock_post.call_args
    assert kwargs["json"] == {"account_number": "123456"}
    assert kwargs["headers"]["X-ElectroCo-Signature"] == (
        expected_signature("POST", "/v2/inquire", kwargs["json"])
    )


def test_v2_status_query_signs_request(monkeypatch):
    import app.integrations.billers.electroco_v2 as module

    fake_response = Mock()
    fake_response.status_code = 200
    fake_response.json.return_value = {
        "client_reference": "PAY-V2-002",
        "provider_reference": "ECO-V2-002",
        "payment_status": "CONFIRMED",
    }

    mock_get = Mock(return_value=fake_response)
    monkeypatch.setattr(module.httpx, "get", mock_get)
    monkeypatch.setenv("ELECTROCO_V2_SIGNING_SECRET", SECRET)

    adapter = ElectroCoV2Adapter()
    result = adapter.query_status("ELECTRO_CO", "PAY-V2-002")

    _args, kwargs = mock_get.call_args
    assert kwargs["headers"]["X-ElectroCo-Signature"] == (
        expected_signature(
            "GET", "/v2/status/PAY-V2-002", None
        )
    )
    assert result.status == BillerPayStatus.CONFIRMED
    assert result.biller_ref == "ECO-V2-002"


def test_v2_missing_signing_secret_raises_error(monkeypatch):
    monkeypatch.delenv("ELECTROCO_V2_SIGNING_SECRET", raising=False)

    with pytest.raises(ValueError, match="signing secret"):
        ElectroCoV2Adapter()
