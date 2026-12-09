
from decimal import Decimal

import httpx
import pytest

from app.integrations.billers.topupnet import TopUpNetAdapter
from app.shared.ports.biller_port import BillerPayStatus


@pytest.fixture
def adapter():
    return TopUpNetAdapter()


def mock_response(status_code=200, json_data=None):
    """Create a fake HTTP response for testing."""
    return httpx.Response(
        status_code=status_code,
        json=json_data,
        request=httpx.Request(
            "POST",
            "http://127.0.0.1:8003/topup",
        ),
    )


# --------------------------------------------------
# 1. SUCCESSFUL TOP-UP REQUEST
# --------------------------------------------------

def test_topupnet_pay_returns_accepted(adapter, monkeypatch):
    """TopUpNet should initially return ACCEPTED."""

    response = mock_response(
        json_data={
            "payment_ref": "PAY-001",
            "biller_ref": "TOPUP-PAY-001",
            "status": "accepted",
        }
    )

    monkeypatch.setattr(
        "app.integrations.billers.topupnet.httpx.post",
        lambda *args, **kwargs: response,
    )

    result = adapter.pay(
        biller_code="TOPUP_NET",
        service_code="MOBILE_TOPUP",
        payment_ref="PAY-001",
        amount=Decimal(100),
        input_fields={"phone_number": "01012345678"},
    )

    assert result.status == BillerPayStatus.ACCEPTED
    assert result.biller_ref == "TOPUP-PAY-001"


# --------------------------------------------------
# 2. MISSING PHONE NUMBER
# --------------------------------------------------

def test_topupnet_pay_requires_phone_number(adapter):
    """A phone number must be provided."""

    with pytest.raises(ValueError, match="phone_number is required"):
        adapter.pay(
            biller_code="TOPUP_NET",
            service_code="MOBILE_TOPUP",
            payment_ref="PAY-002",
            amount=Decimal(100),
            input_fields={},
        )


# --------------------------------------------------
# 3. SUCCESSFUL CALLBACK
# --------------------------------------------------

def test_topupnet_success_callback_returns_confirmed():
    """A successful callback should map to CONFIRMED."""

    payload = {
        "payment_ref": "PAY-003",
        "biller_ref": "TOPUP-PAY-003",
        "status": "success",
        "message": "Top-up completed successfully",
    }

    result = TopUpNetAdapter.normalize_callback(payload)

    assert result.status == BillerPayStatus.CONFIRMED
    assert result.biller_ref == "TOPUP-PAY-003"
    assert result.reason is None


# --------------------------------------------------
# 4. FAILED CALLBACK
# --------------------------------------------------

def test_topupnet_failed_callback_returns_refused():
    """A failed callback should map to REFUSED."""

    payload = {
        "payment_ref": "PAY-004",
        "biller_ref": "TOPUP-PAY-004",
        "status": "failed",
        "error_code": "TOPUP_FAILED",
        "message": "Top-up was unsuccessful",
    }

    result = TopUpNetAdapter.normalize_callback(payload)

    assert result.status == BillerPayStatus.REFUSED
    assert result.biller_ref == "TOPUP-PAY-004"
    assert result.reason == "Top-up was unsuccessful"


# --------------------------------------------------
# 5. QUERY PAYMENT STATUS
# --------------------------------------------------

def test_topupnet_query_status_returns_confirmed(
    adapter,
    monkeypatch,
):
    """The adapter should retrieve and normalize the final result."""

    response = httpx.Response(
        status_code=200,
        json={
            "payment_ref": "PAY-005",
            "biller_ref": "TOPUP-PAY-005",
            "callback_status": "success",
            "callback_delivered": True,
            "callback_error": None,
        },
        request=httpx.Request(
            "GET",
            "http://127.0.0.1:8003/admin/payments/PAY-005",
        ),
    )

    def fake_get(url, **kwargs):
        assert url.endswith("/admin/payments/PAY-005")
        return response

    monkeypatch.setattr(
        "app.integrations.billers.topupnet.httpx.get",
        fake_get,
    )

    result = adapter.query_status(
        biller_code="TOPUP_NET",
        payment_ref="PAY-005",
    )

    assert result.status == BillerPayStatus.CONFIRMED
    assert result.biller_ref == "TOPUP-PAY-005"


# --------------------------------------------------
# 6. UNKNOWN CALLBACK STATUS
# --------------------------------------------------

def test_topupnet_unknown_callback_returns_timeout():
    """An unknown callback status should not be confirmed."""

    payload = {
        "payment_ref": "PAY-006",
        "biller_ref": "TOPUP-PAY-006",
        "status": "pending",
    }

    result = TopUpNetAdapter.normalize_callback(payload)

    assert result.status == BillerPayStatus.TIMEOUT
