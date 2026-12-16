import uuid
from abc import ABC, abstractmethod
from datetime import timedelta
from typing import Any
from uuid import UUID

from app.modules.payments.locking import get_payment_for_update
from app.modules.payments.models import BillerCallback, Payment
from app.modules.payments.service import PaymentNotFoundError, PaymentService
from app.modules.payments.state_machine import PaymentLifecycle, PaymentStatus
from app.shared.ports.biller_port import BillerPayStatus


class PaymentCommand(ABC):
    """Command interface for asynchronous payment resolution actions."""

    @abstractmethod
    def execute(self) -> None:
        ...


class RetryUnknownPaymentCommand(PaymentCommand):
    """Queries the biller for an Unknown payment at 1m, 5m, and 15m intervals."""

    RETRY_OFFSETS_MINUTES = (1, 5, 15)

    def __init__(self, service: PaymentService, payment_ref: str) -> None:
        self.service = service
        self.payment_ref = payment_ref

    def execute(self) -> None:
        try:
            payment = get_payment_for_update(
                self.service.db,
                self.payment_ref,
            )
            if payment is None:
                raise PaymentNotFoundError(f"Payment '{self.payment_ref}' not found.")

            if payment.state != PaymentStatus.UNKNOWN.value:
                self.service.db.rollback()
                return

            info = self.service.catalog_port.validate_and_get_service(
                biller_id=UUID(payment.biller_id),
                service_id=UUID(payment.service_id),
                input_fields=payment.customer_inputs,
            )

            lifecycle = PaymentLifecycle(
                payment_ref=payment.reference,
                clock=self.service.clock,
                initial_status=PaymentStatus.UNKNOWN,
            )

            result = self.service.biller_port.query_status(
                biller_code=info.biller_code,
                payment_ref=payment.reference,
            )

            if result.status == BillerPayStatus.CONFIRMED:
                self.service._complete_payment(
                    payment,
                    lifecycle,
                    f"Confirmed on status retry #{payment.retry_count + 1}",
                    "RETRY_WORKER",
                )
                return

            if result.status == BillerPayStatus.REFUSED:
                self.service._fail_and_refund_payment(
                    payment,
                    lifecycle,
                    result.reason or f"Refused on status retry #{payment.retry_count + 1}",
                    "RETRY_WORKER",
                )
                return

            # Still unresolved (TIMEOUT / ACCEPTED)
            payment.retry_count += 1
            payment.updated_at = self.service.clock.now()
            self.service.db.commit()
        except Exception:
            self.service.db.rollback()
            raise



class HandleBillerCallbackCommand(PaymentCommand):
    """Logs and applies an asynchronous biller webhook callback to SentToBiller or Unknown payments."""

    def __init__(
        self,
        service: PaymentService,
        payment_ref: str,
        status: BillerPayStatus,
        external_ref: str = "",
        payload_json: dict[str, Any] | None = None,
        reason: str | None = None,
    ) -> None:
        self.service = service
        self.payment_ref = payment_ref
        self.status = status
        self.external_ref = external_ref
        self.payload_json = payload_json or {}
        self.reason = reason

    def execute(self) -> None:
        try:
            payment = get_payment_for_update(
                self.service.db,
                self.payment_ref,
            )
            if payment is None:
                raise PaymentNotFoundError(f"Payment '{self.payment_ref}' not found.")

            now = self.service.clock.now()
            is_terminal = payment.state not in (
                PaymentStatus.SENT_TO_BILLER.value,
                PaymentStatus.UNKNOWN.value,
            )
            is_duplicate = any(
                cb.external_ref == self.external_ref and cb.raw_status == self.status.value
                for cb in payment.callbacks
                if self.external_ref
            ) or is_terminal
            is_conflicting = (
                payment.state == PaymentStatus.COMPLETED.value
                and self.status == BillerPayStatus.REFUSED
            ) or (
                payment.state in (PaymentStatus.FAILED.value, PaymentStatus.REFUNDED.value)
                and self.status == BillerPayStatus.CONFIRMED
            )

            self.service.db.add(
                BillerCallback(
                    id=str(uuid.uuid4()),
                    payment_id=payment.id,
                    external_ref=self.external_ref,
                    raw_status=self.status.value,
                    payload_json=self.payload_json,
                    is_duplicate=is_duplicate,
                    is_conflicting=is_conflicting,
                    received_at=now,
                )
            )

            if is_terminal:
                self.service.db.commit()
                return

            lifecycle = PaymentLifecycle(
                payment_ref=payment.reference,
                clock=self.service.clock,
                initial_status=PaymentStatus(payment.state),
            )

            if self.status == BillerPayStatus.CONFIRMED:
                self.service._complete_payment(
                    payment,
                    lifecycle,
                    "Confirmed via asynchronous biller callback",
                    "BILLER_CALLBACK",
                )
            elif self.status == BillerPayStatus.REFUSED:
                self.service._fail_and_refund_payment(
                    payment,
                    lifecycle,
                    self.reason or "Refused via asynchronous biller callback",
                    "BILLER_CALLBACK",
                )
            else:
                self.service.db.commit()
        except Exception:
            self.service.db.rollback()
            raise



class ExpireCallbackDeadlineCommand(PaymentCommand):
    """Transitions SentToBiller payments to Unknown when callback deadline expires (US-14 / Hard case 2)."""

    def __init__(self, service: PaymentService, payment_ref: str) -> None:
        self.service = service
        self.payment_ref = payment_ref

    def execute(self) -> None:
        try:
            payment = get_payment_for_update(
                self.service.db,
                self.payment_ref,
            )
            if payment is None:
                raise PaymentNotFoundError(f"Payment '{self.payment_ref}' not found.")

            if payment.state != PaymentStatus.SENT_TO_BILLER.value:
                self.service.db.rollback()
                return

            now = self.service.clock.now()
            created = payment.created_at
            if created.tzinfo is None:
                created = created.replace(tzinfo=now.tzinfo)
            if now < created + self.service.get_callback_timeout():
                self.service.db.rollback()
                return

            lifecycle = PaymentLifecycle(
                payment_ref=payment.reference,
                clock=self.service.clock,
                initial_status=PaymentStatus(payment.state),
            )
            payment.unknown_since = now
            lifecycle.timeout(
                reason="Async callback deadline expired; moved to Unknown with funds held"
            )
            self.service._persist_transitions(
                payment,
                lifecycle,
                triggered_by="DEADLINE_WORKER",
            )
            self.service.db.commit()
        except Exception:
            self.service.db.rollback()
            raise



class PaymentCommandInvoker:
    """Executes due retry and deadline-expiry commands across pending payments."""

    RETRY_OFFSETS_MINUTES = (1, 5, 15)

    def __init__(self, service: PaymentService) -> None:
        self.service = service

    def run_due_tasks(self) -> int:
        now = self.service.clock.now()
        executed = 0

        pending = (
            self.service.db.query(Payment)
            .filter(
                Payment.state.in_(
                    [PaymentStatus.SENT_TO_BILLER.value, PaymentStatus.UNKNOWN.value]
                )
            )
            .all()
        )

        for payment in pending:
            if payment.state == PaymentStatus.SENT_TO_BILLER.value:
                created = payment.created_at
                if created.tzinfo is None:
                    created = created.replace(tzinfo=now.tzinfo)
                if now >= created + self.service.get_callback_timeout():
                    ExpireCallbackDeadlineCommand(self.service, payment.reference).execute()
                    executed += 1
                continue

            if (
                payment.state == PaymentStatus.UNKNOWN.value
                and payment.unknown_since is not None
                and payment.retry_count < len(self.RETRY_OFFSETS_MINUTES)
            ):
                unknown_since = payment.unknown_since
                if unknown_since.tzinfo is None:
                    unknown_since = unknown_since.replace(tzinfo=now.tzinfo)
                due_at = unknown_since + timedelta(
                    minutes=self.RETRY_OFFSETS_MINUTES[payment.retry_count]
                )
                if now >= due_at:
                    RetryUnknownPaymentCommand(self.service, payment.reference).execute()
                    executed += 1

        return executed


class ResolveSettlementPaymentCommand(PaymentCommand):
    """Resolves an Unknown payment using a verified settlement result."""

    def __init__(
        self,
        service: PaymentService,
        payment_ref: str,
        confirmed: bool,
    ) -> None:
        self.service = service
        self.payment_ref = payment_ref
        self.confirmed = confirmed

    def execute(self) -> None:
        try:
            payment = get_payment_for_update(
                self.service.db,
                self.payment_ref,
            )

            if payment is None:
                raise PaymentNotFoundError(
                    f"Payment '{self.payment_ref}' not found."
                )

            if payment.state != PaymentStatus.UNKNOWN.value:
                self.service.db.rollback()
                return

            lifecycle = PaymentLifecycle(
                payment_ref=payment.reference,
                clock=self.service.clock,
                initial_status=PaymentStatus.UNKNOWN,
            )

            if self.confirmed:
                self.service._complete_payment(
                    payment,
                    lifecycle,
                    "Confirmed via settlement reconciliation",
                    "RECONCILIATION",
                )
                return

            self.service._fail_and_refund_payment(
                payment,
                lifecycle,
                "Failure confirmed via settlement reconciliation",
                "RECONCILIATION",
            )
        except Exception:
            self.service.db.rollback()
            raise
