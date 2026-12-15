
import hashlib
import hmac
import json
import os
from decimal import Decimal
from typing import Any

import httpx

from app.shared.ports.biller_port import (
    BillerInquiryResult,
    BillerPayResult,
    BillerPayStatus,
    BillerUnavailableError,
)


class ElectroCoV2Adapter:
    """ElectroCo API V2 adapter.

    Converts PayLink amounts to piasters at the adapter boundary
    and signs every outgoing request using HMAC-SHA256.
    """

    def __init__(
        self,
        base_url: str = "http://127.0.0.1:8001",
        timeout: float = 10.0,
    ) -> None:
        secret = os.getenv("ELECTROCO_V2_SIGNING_SECRET")

        if not secret:
            raise ValueError(
                "ElectroCo V2 signing secret is missing. "
                "Set ELECTROCO_V2_SIGNING_SECRET."
            )

        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.signing_secret = secret.encode("utf-8")

    @staticmethod
    def _canonical_body(payload: dict[str, Any] | None) -> str:
        if payload is None:
            return ""

        return json.dumps(
            payload,
            sort_keys=True,
            separators=(",", ":"),
        )

    def _signature(
        self,
        method: str,
        path: str,
        payload: dict[str, Any] | None = None,
    ) -> str:
        body = self._canonical_body(payload)
        message = f"{method.upper()}\n{path}\n{body}"

        return hmac.new(
            self.signing_secret,
            message.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()

    def _headers(
        self,
        method: str,
        path: str,
        payload: dict[str, Any] | None = None,
    ) -> dict[str, str]:
        return {
            "Content-Type": "application/json",
            "X-ElectroCo-Signature": self._signature(
                method, path, payload
            ),
        }

    @staticmethod
    def _account_number(input_fields: dict[str, Any]) -> str:
        account_number = (
            input_fields.get("account_number")
            or input_fields.get("meter_number")
        )

        if not account_number:
            raise ValueError("Account number is required.")

        return str(account_number)

    @staticmethod
    def _to_piasters(amount: Decimal) -> int:
        if not isinstance(amount, Decimal):
            raise TypeError("Payment amount must be a Decimal.")

        if not amount.is_finite() or amount <= 0:
            raise ValueError("Payment amount must be positive and finite.")

        if amount != amount.quantize(Decimal("0.01")):
            raise ValueError(
                "Payment amount cannot have more than 2 decimal places."
            )

        return int(amount * Decimal(100))

    @staticmethod
    def _response_json(response: httpx.Response) -> dict[str, Any]:
        data = response.json()

        if not isinstance(data, dict):
            raise TypeError("ElectroCo returned an invalid response.")

        return data

    def inquire(
        self,
        biller_code: str,
        service_code: str,
        input_fields: dict[str, Any],
    ) -> BillerInquiryResult:
        path = "/v2/inquire"
        payload = {
            "account_number": self._account_number(input_fields),
        }

        try:
            response = httpx.post(
                f"{self.base_url}{path}",
                json=payload,
                headers=self._headers("POST", path, payload),
                timeout=self.timeout,
            )
        except httpx.TimeoutException as exc:
            raise BillerUnavailableError(
                "ElectroCo V2 inquiry timed out."
            ) from exc
        except httpx.RequestError as exc:
            raise BillerUnavailableError(
                "ElectroCo V2 is unavailable."
            ) from exc

        if response.status_code >= 400:
            raise BillerUnavailableError(
                f"ElectroCo V2 inquiry failed: HTTP {response.status_code}"
            )

        data = self._response_json(response)

        due_amount_piasters = data.get("due_amount_piasters")
        if due_amount_piasters is None:
            raise BillerUnavailableError(
                "ElectroCo V2 response is missing due_amount_piasters."
            )

        bill_amount = Decimal(str(due_amount_piasters)) / Decimal(100)

        return BillerInquiryResult(
            bill_amount=bill_amount,
            raw_response=data,
        )

    def pay(
        self,
        biller_code: str,
        service_code: str,
        payment_ref: str,
        amount: Decimal,
        input_fields: dict[str, Any],
    ) -> BillerPayResult:
        path = "/v2/pay"
        payload = {
            "client_reference": payment_ref,
            "account_number": self._account_number(input_fields),
            "amount_piasters": self._to_piasters(amount),
        }

        try:
            response = httpx.post(
                f"{self.base_url}{path}",
                json=payload,
                headers=self._headers("POST", path, payload),
                timeout=self.timeout,
            )
        except httpx.TimeoutException:
            return BillerPayResult(
                status=BillerPayStatus.TIMEOUT,
                reason="ElectroCo V2 payment timed out.",
            )
        except httpx.RequestError:
            return BillerPayResult(
                status=BillerPayStatus.TIMEOUT,
                reason="ElectroCo V2 is unavailable.",
            )

        if response.status_code >= 500:
            return BillerPayResult(
                status=BillerPayStatus.TIMEOUT,
                reason=f"ElectroCo V2 server error: HTTP {response.status_code}",
            )

        if response.status_code >= 400:
            return BillerPayResult(
                status=BillerPayStatus.REFUSED,
                reason=f"ElectroCo V2 rejected payment: HTTP {response.status_code}",
            )

        data = self._response_json(response)

        return BillerPayResult(
            status=BillerPayStatus.CONFIRMED,
            biller_ref=data.get("provider_reference"),
            raw_response=data,
        )

    def query_status(
        self,
        biller_code: str,
        payment_ref: str,
    ) -> BillerPayResult:
        path = f"/v2/status/{payment_ref}"

        try:
            response = httpx.get(
                f"{self.base_url}{path}",
                headers=self._headers("GET", path),
                timeout=self.timeout,
            )
        except (httpx.TimeoutException, httpx.RequestError):
            return BillerPayResult(
                status=BillerPayStatus.TIMEOUT,
                reason="Could not retrieve ElectroCo V2 payment status.",
            )

        if response.status_code >= 400:
            return BillerPayResult(
                status=BillerPayStatus.TIMEOUT,
                reason=f"ElectroCo V2 status unavailable: HTTP {response.status_code}",
            )

        data = self._response_json(response)
        status_value = data.get("payment_status", "TIMEOUT")

        try:
            status = BillerPayStatus(status_value)
        except ValueError:
            status = BillerPayStatus.TIMEOUT

        return BillerPayResult(
            status=status,
            biller_ref=data.get("provider_reference"),
            raw_response=data,
        )
