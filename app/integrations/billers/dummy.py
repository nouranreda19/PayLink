
from decimal import Decimal

from app.integrations.billers.dummy_config import DummyBillerConfig
from app.shared.ports.biller_port import (
    BillerInquiryResult,
    BillerPayResult,
    BillerPayStatus,
)


class DummyBillerAdapter:
    """Deterministic mock adapter for the DUMMY_CO biller."""

    def __init__(self) -> None:
        self.config = DummyBillerConfig.from_env()
        self._payments: dict[str, BillerPayResult] = {}

    def inquire(
        self,
        biller_code: str,
        service_code: str,
        input_fields: dict,
    ) -> BillerInquiryResult:
        return BillerInquiryResult(
            bill_amount=self.config.bill_amount,
            raw_response={
                "biller_code": biller_code,
                "service_code": service_code,
                "status": "SUCCESS",
            },
        )

    def pay(
        self,
        biller_code: str,
        service_code: str,
        payment_ref: str,
        amount: Decimal,
        input_fields: dict,
    ) -> BillerPayResult:
        if amount <= 0:
            return BillerPayResult(
                status=BillerPayStatus.REFUSED,
                reason="Amount must be positive",
            )

        result = BillerPayResult(
            status=BillerPayStatus.CONFIRMED,
            biller_ref=f"{self.config.reference_prefix}-{payment_ref}",
            raw_response={
                "status": "CONFIRMED",
                "payment_ref": payment_ref,
                "amount": str(amount),
            },
        )

        self._payments[payment_ref] = result
        return result

    def query_status(
        self,
        biller_code: str,
        payment_ref: str,
    ) -> BillerPayResult:
        return self._payments.get(
            payment_ref,
            BillerPayResult(
                status=BillerPayStatus.REFUSED,
                reason="Payment reference not found",
            ),
        )
