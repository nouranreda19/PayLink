
import os
from decimal import Decimal
from typing import Any

import httpx

from app.shared.ports.biller_port import (
    BillerInquiryResult,
    BillerPayResult,
    BillerPayStatus,
    BillerTimeoutError,
    BillerUnavailableError,
)


class ElectroCoAdapter:
    """HTTP adapter for the ElectroCo electricity biller."""

    def __init__(
        self,
        base_url: str | None = None,
        timeout: float = 10.0,
    ) -> None:
        resolved_base_url = base_url or os.getenv(
            "ELECTROCO_BASE_URL", "http://127.0.0.1:8001"
        )
        self.base_url = resolved_base_url.rstrip("/")
        self.timeout = timeout

    def inquire(
        self,
        biller_code: str,
        service_code: str,
        input_fields: dict[str, Any],
    ) -> BillerInquiryResult:

        meter_number = input_fields.get("meter_number")

        if not meter_number:
            raise ValueError("meter_number is required for ElectroCo.")

        try:
            response = httpx.post(
                f"{self.base_url}/inquire",
                json={"meter_number": meter_number},
                timeout=self.timeout,
            )
            response.raise_for_status()

        except httpx.TimeoutException as exc:
            raise BillerTimeoutError(
                "ElectroCo inquiry timed out."
            ) from exc

        except httpx.HTTPError as exc:
            raise BillerUnavailableError(
                f"ElectroCo inquiry failed: {exc}"
            ) from exc

        data = response.json()

        return BillerInquiryResult(
            bill_amount=Decimal(str(data["bill_amount"])),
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

        meter_number = input_fields.get("meter_number")

        if not meter_number:
            raise ValueError("meter_number is required for ElectroCo.")

        try:
            response = httpx.post(
                f"{self.base_url}/pay",
                json={
                    "payment_ref": payment_ref,
                    "meter_number": meter_number,
                    "amount": str(amount),
                },
                timeout=self.timeout,
            )

        except httpx.TimeoutException:
            return BillerPayResult(
                status=BillerPayStatus.TIMEOUT,
                reason="ElectroCo payment timed out; outcome is unknown.",
            )

        except httpx.HTTPError as exc:
            return BillerPayResult(
                status=BillerPayStatus.TIMEOUT,
                reason=f"ElectroCo communication error; outcome is unknown: {exc}",
            )

        if response.status_code >= 500:
            return BillerPayResult(
                status=BillerPayStatus.TIMEOUT,
                reason="ElectroCo returned a server error; outcome is unknown.",
                raw_response={"body": response.text},
            )

        if response.status_code >= 400:
            return BillerPayResult(
                status=BillerPayStatus.REFUSED,
                reason=f"ElectroCo rejected the request: {response.text}",
                raw_response={"body": response.text},
            )

        data = response.json()

        return BillerPayResult(
            status=BillerPayStatus.CONFIRMED,
            biller_ref=data.get("biller_ref"),
            raw_response=data,
        )

    

    def query_status(
        self,
        biller_code: str,
        payment_ref: str,
    ) -> BillerPayResult:

        try:
            response = httpx.get(
                f"{self.base_url}/status/{payment_ref}",
                timeout=self.timeout,
            )

        except httpx.TimeoutException:
            return BillerPayResult(
                status=BillerPayStatus.TIMEOUT,
                reason="ElectroCo status check timed out.",
            )

        except httpx.HTTPError as exc:
            return BillerPayResult(
                status=BillerPayStatus.TIMEOUT,
                reason=f"ElectroCo status check failed: {exc}",
            )

        if response.status_code == 404:
            return BillerPayResult(
                status=BillerPayStatus.TIMEOUT,
                reason="Payment not found; outcome is still unknown.",
                raw_response={"body": response.text},
            )

        if response.status_code >= 500:
            return BillerPayResult(
                status=BillerPayStatus.TIMEOUT,
                reason="ElectroCo server error during status check.",
                raw_response={"body": response.text},
            )

        if response.status_code >= 400:
            return BillerPayResult(
                status=BillerPayStatus.TIMEOUT,
                reason=f"ElectroCo could not confirm payment status: {response.text}",
                raw_response={"body": response.text},
            )

        data = response.json()

        try:
            status = BillerPayStatus(data["status"].upper())
        except (KeyError, ValueError, AttributeError):
            return BillerPayResult(
                status=BillerPayStatus.TIMEOUT,
                reason="ElectroCo returned an unknown payment status.",
                raw_response=data,
            )

        return BillerPayResult(
            status=status,
            biller_ref=data.get("biller_ref"),
            raw_response=data,
        )


