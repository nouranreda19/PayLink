from abc import ABC, abstractmethod
from datetime import timedelta

from app.modules.payments.models import Payment
from app.modules.payments.service import PaymentNotFoundError, PaymentService
from app.modules.payments.state_machine import PaymentLifecycle, PaymentStatus
from app.shared.ports.biller_port import BillerPayStatus


class PaymentCommand(ABC):
    """Command interface for asynchronous payment resolution actions."""

    @abstractmethod
    def execute(self) -> None:
        ...


class RetryUnknownPaymentCommand(PaymentCommand):
    """Queries the biller for an Unknown payment with exponential backoff (2m, 4m, 8m)."""

    MAX_RETRIES = 3
    BASE_BACKOFF_MINUTES = 2

    def __init__(self, service: PaymentService, payment_ref: str) -> None:
        self.service = service
        self.payment_ref = payment_ref

    def execute(self) -> None:
        payment = (
            self.service.db.query(Payment)
            .filter(Payment.reference == self.payment_ref)
            .one_or_none()
        )
        if payment is None:
            raise PaymentNotFoundError(f"Payment '{self.payment_ref}' not found.")

        if payment.status != PaymentStatus.UNKNOWN.value:
            return

        lifecycle = PaymentLifecycle(
            payment_ref=payment.reference,
            clock=self.service.clock,
            initial_status=PaymentStatus.UNKNOWN,
        )

        result = self.service.biller_port.query_status(
            biller_code=payment.biller_code,
            payment_ref=payment.reference,
        )

        if result.status == BillerPayStatus.CONFIRMED:
            payment.next_retry_at = None
            payment.callback_deadline = None
            self.service._complete_payment(
                payment,
                lifecycle,
                result.biller_ref,
                f"Confirmed on status retry #{payment.retry_count + 1}",
            )
            return

        if result.status == BillerPayStatus.REFUSED:
            payment.next_retry_at = None
            payment.callback_deadline = None
            self.service._fail_and_refund_payment(
                payment,
                lifecycle,
                result.reason or f"Refused on status retry #{payment.retry_count + 1}",
            )
            return

        # Still unresolved (TIMEOUT / ACCEPTED)
        payment.retry_count += 1
        if payment.retry_count >= self.MAX_RETRIES:
            payment.next_retry_at = None
            payment.callback_deadline = None
            self.service._fail_and_refund_payment(
                payment,
                lifecycle,
                f"Payment unresolved after {self.MAX_RETRIES} status retries; auto-refunded",
            )
        else:
            delay_minutes = self.BASE_BACKOFF_MINUTES * (2 ** payment.retry_count)
            payment.next_retry_at = self.service.clock.now() + timedelta(minutes=delay_minutes)
            payment.updated_at = self.service.clock.now()
            self.service.db.commit()


class HandleBillerCallbackCommand(PaymentCommand):
    """Applies an asynchronous biller webhook callback to SentToBiller or Unknown payments."""

    def __init__(
        self,
        service: PaymentService,
        payment_ref: str,
        status: BillerPayStatus,
        biller_ref: str | None = None,
        reason: str | None = None,
    ) -> None:
        self.service = service
        self.payment_ref = payment_ref
        self.status = status
        self.biller_ref = biller_ref
        self.reason = reason

    def execute(self) -> None:
        payment = (
            self.service.db.query(Payment)
            .filter(Payment.reference == self.payment_ref)
            .one_or_none()
        )
        if payment is None:
            raise PaymentNotFoundError(f"Payment '{self.payment_ref}' not found.")

        # Idempotent callback handling: ignore if already in a terminal/settled state
        if payment.status not in (
            PaymentStatus.SENT_TO_BILLER.value,
            PaymentStatus.UNKNOWN.value,
        ):
            return

        lifecycle = PaymentLifecycle(
            payment_ref=payment.reference,
            clock=self.service.clock,
            initial_status=PaymentStatus(payment.status),
        )

        if self.status == BillerPayStatus.CONFIRMED:
            payment.next_retry_at = None
            payment.callback_deadline = None
            self.service._complete_payment(
                payment,
                lifecycle,
                self.biller_ref or payment.biller_ref,
                "Confirmed via asynchronous biller callback",
            )
        elif self.status == BillerPayStatus.REFUSED:
            payment.next_retry_at = None
            payment.callback_deadline = None
            self.service._fail_and_refund_payment(
                payment,
                lifecycle,
                self.reason or "Refused via asynchronous biller callback",
            )


class ExpireCallbackDeadlineCommand(PaymentCommand):
    """Fails and auto-refunds payments that exceeded their 15-minute callback deadline."""

    def __init__(self, service: PaymentService, payment_ref: str) -> None:
        self.service = service
        self.payment_ref = payment_ref

    def execute(self) -> None:
        payment = (
            self.service.db.query(Payment)
            .filter(Payment.reference == self.payment_ref)
            .one_or_none()
        )
        if payment is None:
            raise PaymentNotFoundError(f"Payment '{self.payment_ref}' not found.")

        if payment.status not in (
            PaymentStatus.SENT_TO_BILLER.value,
            PaymentStatus.UNKNOWN.value,
        ):
            return

        now = self.service.clock.now()
        if payment.callback_deadline is not None:
            deadline = payment.callback_deadline
            if deadline.tzinfo is None:
                deadline = deadline.replace(tzinfo=now.tzinfo)
            if now < deadline:
                return

        lifecycle = PaymentLifecycle(
            payment_ref=payment.reference,
            clock=self.service.clock,
            initial_status=PaymentStatus(payment.status),
        )
        payment.next_retry_at = None
        payment.callback_deadline = None
        self.service._fail_and_refund_payment(
            payment,
            lifecycle,
            "Callback deadline expired without confirmation; auto-refunded",
        )


class PaymentCommandInvoker:
    """Executes due retry and deadline-expiry commands across pending payments."""

    def __init__(self, service: PaymentService) -> None:
        self.service = service

    def run_due_tasks(self) -> int:
        now = self.service.clock.now()
        executed = 0

        pending = (
            self.service.db.query(Payment)
            .filter(
                Payment.status.in_(
                    [PaymentStatus.SENT_TO_BILLER.value, PaymentStatus.UNKNOWN.value]
                )
            )
            .all()
        )

        for payment in pending:
            if payment.callback_deadline is not None:
                deadline = payment.callback_deadline
                if deadline.tzinfo is None:
                    deadline = deadline.replace(tzinfo=now.tzinfo)
                if now >= deadline:
                    ExpireCallbackDeadlineCommand(self.service, payment.reference).execute()
                    executed += 1
                    continue

            if (
                payment.status == PaymentStatus.UNKNOWN.value
                and payment.next_retry_at is not None
            ):
                retry_at = payment.next_retry_at
                if retry_at.tzinfo is None:
                    retry_at = retry_at.replace(tzinfo=now.tzinfo)
                if now >= retry_at:
                    RetryUnknownPaymentCommand(self.service, payment.reference).execute()
                    executed += 1

        return executed
