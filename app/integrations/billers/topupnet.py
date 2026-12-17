import os
from decimal import Decimal
from typing import Any

import httpx

from app.shared.ports.biller_port import (
    BillerInquiryResult,
    BillerPayResult,
    BillerPayStatus,
)


class TopUpNetAdapter:
    """Adapter for integrating PayLink with TopUpNet."""

    def __init__(
        self,
        base_url: str | None = None,
        callback_url: str | None = None,
        timeout: float = 10.0,
    ) -> None:
        resolved_base_url = base_url or os.getenv(
            "TOPUPNET_BASE_URL", "http://127.0.0.1:8003"
        )

        self.base_url = resolved_base_url.rstrip("/")

        self.callback_url = callback_url or os.getenv(
            "TOPUPNET_CALLBACK_URL",
            "http://127.0.0.1:8000/api/v1/payments/callbacks/TOPUP_NET",
        )

        self.timeout = timeout

    def inquire(
        self,
        biller_code: str,
        service_code: str,
        input_fields: dict[str, Any],
    ) -> BillerInquiryResult:
        """
        TopUpNet is a prepaid top-up service.
        It does not support bill inquiries.
        """
        raise NotImplementedError(
            "TopUpNet does not support bill inquiries."
        )

    def pay(
        self,
        biller_code: str,
        service_code: str,
        payment_ref: str,
        amount: Decimal,
        input_fields: dict[str, Any],
    ) -> BillerPayResult:
        """Submit a top-up and return the initial ACCEPTED response."""

        phone_number = input_fields.get("phone_number")

        if not phone_number:
            raise ValueError(
                "phone_number is required for TopUpNet."
            )

        if not amount.is_finite() or amount <= 0:
            raise ValueError(
                "TopUpNet amount must be a positive finite number."
            )

        payload = {
            "payment_ref": payment_ref,
            "phone_number": phone_number,
            "amount": str(amount),
            "callback_url": self.callback_url,
        }

        try:
            response = httpx.post(
                f"{self.base_url}/topup",
                json=payload,
                timeout=self.timeout,
            )
            response.raise_for_status()

        except httpx.TimeoutException:
            return BillerPayResult(
                status=BillerPayStatus.TIMEOUT,
                reason=(
                    "TopUpNet request timed out; "
                    "payment outcome is unknown."
                ),
            )

        except httpx.HTTPError as exc:
            return BillerPayResult(
                status=BillerPayStatus.TIMEOUT,
                reason=(
                    "TopUpNet communication error; "
                    f"payment outcome is unknown: {exc}"
                ),
            )

        try:
            data = response.json()
        except ValueError:
            return BillerPayResult(
                status=BillerPayStatus.TIMEOUT,
                reason="TopUpNet returned an invalid JSON response.",
                raw_response={"body": response.text},
            )

        if str(data.get("status", "")).lower() != "accepted":
            return BillerPayResult(
                status=BillerPayStatus.REFUSED,
                reason="TopUpNet did not accept the top-up request.",
                raw_response=data,
            )

        return BillerPayResult(
            status=BillerPayStatus.ACCEPTED,
            biller_ref=data.get("biller_ref"),
            raw_response=data,
        )

    @staticmethod
    def normalize_callback(
        payload: dict[str, Any],
    ) -> BillerPayResult:
        """
        Translate TopUpNet callback results into PayLink statuses.

        This helper does not update a payment or process the callback.
        Payment Processing owns that operation.
        """

        callback_status = str(
            payload.get("status", "")
        ).upper()

        if callback_status in ("SUCCESS", "CONFIRMED"):
            status = BillerPayStatus.CONFIRMED
            reason = None

        elif callback_status in ("FAILED", "REFUSED"):
            status = BillerPayStatus.REFUSED
            reason = (
                payload.get("reason")
                or payload.get("message")
                or payload.get("error_code")
                or "TopUpNet payment failed."
            )

        else:
            status = BillerPayStatus.TIMEOUT
            reason = "Unknown TopUpNet callback status."

        return BillerPayResult(
            status=status,
            biller_ref=payload.get("biller_ref"),
            reason=reason,
            raw_response=payload,
        )

    def query_status(
        self,
        biller_code: str,
        payment_ref: str,
    ) -> BillerPayResult:
        """Query the mock server for a top-up's final result."""

        try:
            response = httpx.get(
                f"{self.base_url}/admin/payments/{payment_ref}",
                timeout=self.timeout,
            )

        except httpx.TimeoutException:
            return BillerPayResult(
                status=BillerPayStatus.TIMEOUT,
                reason="TopUpNet status check timed out.",
            )

        except httpx.HTTPError as exc:
            return BillerPayResult(
                status=BillerPayStatus.TIMEOUT,
                reason=f"TopUpNet status check failed: {exc}",
            )

        if response.status_code == 404:
            return BillerPayResult(
                status=BillerPayStatus.TIMEOUT,
                reason="TopUpNet payment status is not available yet.",
                raw_response={"body": response.text},
            )

        if response.status_code >= 400:
            return BillerPayResult(
                status=BillerPayStatus.TIMEOUT,
                reason="TopUpNet could not confirm payment status.",
                raw_response={"body": response.text},
            )

        try:
            data = response.json()
        except ValueError:
            return BillerPayResult(
                status=BillerPayStatus.TIMEOUT,
                reason="TopUpNet returned invalid status JSON.",
                raw_response={"body": response.text},
            )

        # Convert the mock server's stored callback result
        # into the standard PayLink result format.
        callback_payload = {
            "payment_ref": data.get("payment_ref"),
            "biller_ref": data.get("biller_ref"),
            "status": data.get("callback_status"),
            "message": data.get("callback_error"),
        }

        return self.normalize_callback(callback_payload)
