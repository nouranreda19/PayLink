from typing import Any

from app.integrations.billers.factory import BillerFactory
from app.shared.ports.biller_port import (
    BillerInquiryResult,
    BillerPayResult,
    BillerPort,
)


class BillerGatewayAdapter(BillerPort):
    """Routes biller requests to the correct biller adapter."""

    def __init__(self) -> None:
        self.factory = BillerFactory()

    def inquire(
        self,
        biller_code: str,
        service_code: str,
        input_fields: dict[str, Any],
    ) -> BillerInquiryResult:
        adapter = self.factory.create(biller_code)
        return adapter.inquire(
            biller_code=biller_code,
            service_code=service_code,
            input_fields=input_fields,
        )

    def pay(
        self,
        biller_code: str,
        service_code: str,
        payment_ref: str,
        amount: Any,
        input_fields: dict[str, Any],
    ) -> BillerPayResult:
        adapter = self.factory.create(biller_code)
        return adapter.pay(
            biller_code=biller_code,
            service_code=service_code,
            payment_ref=payment_ref,
            amount=amount,
            input_fields=input_fields,
        )

    def query_status(
        self,
        biller_code: str,
        payment_ref: str,
    ) -> BillerPayResult:
        adapter = self.factory.create(biller_code)
        return adapter.query_status(
            biller_code=biller_code,
            payment_ref=payment_ref,
        )
