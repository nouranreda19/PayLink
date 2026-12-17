import os
from decimal import Decimal, InvalidOperation
from typing import Any
from xml.etree import ElementTree as ET

import httpx

# Import the shared result classes, statuses, and exceptions.
# AquaCo must follow the same interface as the other billers.
from app.shared.ports.biller_port import (
    BillerInquiryResult,
    BillerPayResult,
    BillerPayStatus,
    BillerTimeoutError,
    BillerUnavailableError,
)


class AquaCoAdapter:
    """
    Handles communication between PayLink and AquaCo.

    PayLink uses Python objects, while AquaCo uses SOAP/XML.
    This adapter translates requests and responses between them.
    """

    SOAP_NS = "http://schemas.xmlsoap.org/soap/envelope/"
    AQUACO_NS = "http://aquaco.paylink.local/soap"

    def __init__(
        self,
        base_url: str | None = None,
        timeout: float = 10.0,
    ) -> None:
        resolved_base_url = base_url or os.getenv(
            "AQUACO_BASE_URL", "http://127.0.0.1:8002"
        )

        self.base_url = resolved_base_url.rstrip("/")
        self.timeout = timeout
    # --------------------------------------------------
    # 1. BUILD SOAP REQUEST
    # --------------------------------------------------

    def _build_request(
        self,
        operation: str,
        fields: dict[str, str],
    ) -> bytes:
        """Convert Python data into a SOAP XML request."""

        envelope = ET.Element(
            f"{{{self.SOAP_NS}}}Envelope"
        )

        body = ET.SubElement(
            envelope,
            f"{{{self.SOAP_NS}}}Body",
        )

        operation_element = ET.SubElement(
            body,
            f"{{{self.AQUACO_NS}}}{operation}",
        )

        # Add each request field to the XML operation.
        for key, value in fields.items():
            element = ET.SubElement(
                operation_element,
                f"{{{self.AQUACO_NS}}}{key}",
            )

            element.text = value

        return ET.tostring(
            envelope,
            encoding="utf-8",
            xml_declaration=True,
        )

    # --------------------------------------------------
    # 2. PARSE SOAP RESPONSE
    # --------------------------------------------------

    def _parse_response(
        self,
        content: bytes,
    ) -> dict[str, Any]:
        """Convert AquaCo XML responses into Python dictionaries."""

        try:
            root = ET.fromstring(content)

        except ET.ParseError as exc:
            raise ValueError(
                "AquaCo returned invalid XML."
            ) from exc

        body = root.find(
            f"{{{self.SOAP_NS}}}Body"
        )

        if body is None or len(body) == 0:
            raise ValueError(
                "AquaCo returned an empty SOAP Body."
            )

        result = body[0]

        # Detect SOAP Fault responses.
        if result.tag.split("}")[-1] == "Fault":

            fault = {
                "error_code": "",
                "message": "",
            }

            for element in result.iter():
                name = element.tag.split("}")[-1]

                if name == "errorCode":
                    fault["error_code"] = element.text or ""

                elif name == "faultstring":
                    fault["message"] = element.text or ""

            return {"soap_fault": fault}

        # Convert normal response fields into a dictionary.
        data = {}

        for element in result:
            name = element.tag.split("}")[-1]
            data[name] = element.text or ""

        return data

    # --------------------------------------------------
    # 3. SEND SOAP REQUEST
    # --------------------------------------------------

    def _send_soap(
        self,
        operation: str,
        fields: dict[str, str],
    ) -> dict[str, Any]:
        """Send a SOAP request and parse the response."""

        xml_request = self._build_request(
            operation,
            fields,
        )

        response = httpx.post(
            f"{self.base_url}/soap",
            content=xml_request,
            headers={"Content-Type": "text/xml"},
            timeout=self.timeout,
        )

        data = self._parse_response(response.content)

        # HTTP errors indicate communication problems.
        # SOAP Faults are handled separately.
        if response.status_code >= 400 and "soap_fault" not in data:
            raise httpx.HTTPStatusError(
                "AquaCo returned an HTTP error.",
                request=response.request,
                response=response,
            )

        return data

    # --------------------------------------------------
    # 4. HANDLE SOAP FAULTS
    # --------------------------------------------------

    def _fault_result(
        self,
        data: dict[str, Any],
    ) -> BillerPayResult:
        """Convert AquaCo SOAP Faults into standard PayLink results."""

        fault = data["soap_fault"]

        error_code = fault["error_code"]
        message = fault["message"]

        # Known business errors mean AquaCo explicitly refused payment.
        business_errors = {
            "INVALID_ACCOUNT",
            "INVALID_REQUEST",
            "INVALID_AMOUNT",
            "AMOUNT_EXCEEDS_BILL",
        }

        if error_code in business_errors:
            return BillerPayResult(
                status=BillerPayStatus.REFUSED,
                reason=(
                    f"AquaCo refused the payment: "
                    f"{error_code} - {message}"
                ),
                raw_response=data,
            )

        # Unknown or technical errors leave the outcome uncertain.
        return BillerPayResult(
            status=BillerPayStatus.TIMEOUT,
            reason=(
                f"AquaCo could not confirm the payment: "
                f"{error_code} - {message}"
            ),
            raw_response=data,
        )

    # --------------------------------------------------
    # 5. INQUIRE ABOUT A BILL
    # --------------------------------------------------

    def inquire(
        self,
        biller_code: str,
        service_code: str,
        input_fields: dict[str, Any],
    ) -> BillerInquiryResult:
        """Ask AquaCo for the customer's outstanding bill."""

        account_number = input_fields.get("account_number")

        if not account_number:
            raise ValueError(
                "account_number is required for AquaCo."
            )

        try:
            data = self._send_soap(
                "InquireBill",
                {
                    "accountNumber": str(account_number),
                },
            )

        except httpx.TimeoutException as exc:
            raise BillerTimeoutError(
                "AquaCo inquiry timed out."
            ) from exc

        except httpx.HTTPError as exc:
            raise BillerUnavailableError(
                f"AquaCo inquiry failed: {exc}"
            ) from exc

        except ValueError as exc:
            raise BillerUnavailableError(
                f"AquaCo inquiry returned invalid data: {exc}"
            ) from exc

        if "soap_fault" in data:
            fault = data["soap_fault"]

            raise BillerUnavailableError(
                f"AquaCo inquiry rejected: "
                f"{fault['error_code']} - {fault['message']}"
            )

        try:
            bill_amount = Decimal(data["billAmount"])

            if not bill_amount.is_finite() or bill_amount < 0:
                raise InvalidOperation

        except (KeyError, InvalidOperation, ValueError) as exc:
            raise BillerUnavailableError(
                "AquaCo returned an invalid bill amount."
            ) from exc

        return BillerInquiryResult(
            bill_amount=bill_amount,
            raw_response=data,
        )

    # --------------------------------------------------
    # 6. MAKE A PAYMENT
    # --------------------------------------------------

    def pay(
        self,
        biller_code: str,
        service_code: str,
        payment_ref: str,
        amount: Decimal,
        input_fields: dict[str, Any],
    ) -> BillerPayResult:
        """Send a synchronous payment request to AquaCo."""

        account_number = input_fields.get("account_number")

        if not account_number:
            raise ValueError(
                "account_number is required for AquaCo."
            )

        if not amount.is_finite() or amount <= 0:
            raise ValueError(
                "Payment amount must be positive."
            )

        try:
            data = self._send_soap(
                "PayBill",
                {
                    "paymentReference": payment_ref,
                    "accountNumber": str(account_number),
                    "amount": str(amount),
                },
            )

        except httpx.TimeoutException:
            return BillerPayResult(
                status=BillerPayStatus.TIMEOUT,
                reason=(
                    "AquaCo payment timed out; outcome is unknown."
                ),
            )

        except httpx.HTTPError as exc:
            return BillerPayResult(
                status=BillerPayStatus.TIMEOUT,
                reason=(
                    f"AquaCo communication error; "
                    f"outcome is unknown: {exc}"
                ),
            )

        except ValueError as exc:
            return BillerPayResult(
                status=BillerPayStatus.TIMEOUT,
                reason=(
                    f"AquaCo returned an invalid response: {exc}"
                ),
            )

        # Convert SOAP Faults into standard results.
        if "soap_fault" in data:
            return self._fault_result(data)

        # Successful synchronous payments are CONFIRMED.
        if data.get("status") == "CONFIRMED":
            return BillerPayResult(
                status=BillerPayStatus.CONFIRMED,
                biller_ref=data.get("confirmationReference"),
                raw_response=data,
            )

        # Never assume an unexpected response means success.
        return BillerPayResult(
            status=BillerPayStatus.TIMEOUT,
            reason="AquaCo returned an unknown payment result.",
            raw_response=data,
        )

    # --------------------------------------------------
    # 7. CHECK PAYMENT STATUS
    # --------------------------------------------------

    def query_status(
        self,
        biller_code: str,
        payment_ref: str,
    ) -> BillerPayResult:
        """Ask AquaCo for the result of a previous payment."""

        try:
            data = self._send_soap(
                "QueryPaymentStatus",
                {
                    "paymentReference": payment_ref,
                },
            )

        except httpx.TimeoutException:
            return BillerPayResult(
                status=BillerPayStatus.TIMEOUT,
                reason="AquaCo status check timed out.",
            )

        except httpx.HTTPError as exc:
            return BillerPayResult(
                status=BillerPayStatus.TIMEOUT,
                reason=f"AquaCo status check failed: {exc}",
            )

        except ValueError as exc:
            return BillerPayResult(
                status=BillerPayStatus.TIMEOUT,
                reason=(
                    f"AquaCo returned an invalid status response: {exc}"
                ),
            )

        # Handle SOAP Fault responses.
        if "soap_fault" in data:
            return self._fault_result(data)

        # An unknown payment reference does not prove payment failure.
        if data.get("errorCode") == "PAYMENT_NOT_FOUND":
            return BillerPayResult(
                status=BillerPayStatus.TIMEOUT,
                reason=(
                    "AquaCo has no record of this payment; "
                    "outcome is unknown."
                ),
                raw_response=data,
            )

        try:
            status = BillerPayStatus(
                data["status"].upper()
            )

        except (KeyError, ValueError, AttributeError):
            return BillerPayResult(
                status=BillerPayStatus.TIMEOUT,
                reason="AquaCo returned an unknown payment status.",
                raw_response=data,
            )

        return BillerPayResult(
            status=status,
            biller_ref=data.get("confirmationReference"),
            raw_response=data,
        )
