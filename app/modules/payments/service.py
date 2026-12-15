import hashlib
import json
import logging
import threading
import uuid
from datetime import timedelta
from decimal import Decimal
from typing import ClassVar
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.modules.payments.locking import get_payment_for_update
from app.modules.payments.models import BillerCallback, Payment, PaymentStateHistory
from app.modules.payments.schemas import (
    CallbackLogItem,
    InquiryRequest,
    InquiryResponse,
    PayBillRequest,
    PaymentResponse,
    PaymentSearchResponse,
    StateHistoryItem,
    SupportPaymentDetailResponse,
)
from app.modules.payments.state_machine import PaymentLifecycle, PaymentStatus
from app.shared.clock import Clock
from app.shared.config_service import ConfigService
from app.shared.ports.audit_service import AuditActor, AuditEntityRef, AuditService
from app.shared.ports.biller_port import BillerPayStatus, BillerPort
from app.shared.ports.catalog_port import CatalogPort, CatalogValidationError
from app.shared.ports.event_publisher_port import PaymentEventPublisherPort
from app.shared.ports.fee_port import FeePort
from app.shared.ports.fraud_port import FraudPort
from app.shared.ports.wallet_port import (
    InsufficientFundsError,
    WalletNotFoundError,
    WalletPort,
)

logger = logging.getLogger(__name__)


class AmountMismatchError(Exception):
    pass


class IdempotencyConflictError(Exception):
    pass


class PaymentNotFoundError(Exception):
    pass


class PaymentService:
    IDEMPOTENCY_TTL = timedelta(hours=24)
    CALLBACK_TIMEOUT = timedelta(minutes=15)

    _wallet_locks_guard: ClassVar[threading.Lock] = threading.Lock()
    _wallet_locks: ClassVar[dict[str, threading.Lock]] = {}

    def __init__(
        self,
        db: Session,
        clock: Clock,
        wallet_port: WalletPort,
        biller_port: BillerPort,
        catalog_port: CatalogPort,
        fee_port: FeePort,
        fraud_port: FraudPort,
        audit_service: AuditService | None = None,
        config_service: ConfigService | None = None,
        event_publisher: PaymentEventPublisherPort | None = None,
    ) -> None:
        self.db = db
        self.clock = clock
        self.wallet_port = wallet_port
        self.biller_port = biller_port
        self.catalog_port = catalog_port
        self.fee_port = fee_port
        self.fraud_port = fraud_port
        self.audit_service = audit_service
        self.config_service = config_service
        self.event_publisher = event_publisher

    @classmethod
    def _get_wallet_lock(cls, wallet_id: UUID) -> threading.Lock:
        key = str(wallet_id)
        with cls._wallet_locks_guard:
            if key not in cls._wallet_locks:
                cls._wallet_locks[key] = threading.Lock()
            return cls._wallet_locks[key]

    def _resolve_wallet_id(self, user_id: str) -> UUID:
        row = self.db.execute(
            text("SELECT id FROM wallets WHERE user_id = :uid"),
            {"uid": user_id},
        ).first()

        if row is None:
            raise WalletNotFoundError(f"Wallet for user '{user_id}' not found.")

        return UUID(str(row[0]))

    def _validate_agent(self, agent_id: str) -> None:
        from sqlalchemy import inspect as sa_inspect
        from sqlalchemy.exc import SQLAlchemyError

        try:
            bind = self.db.get_bind()
            cols = {c["name"] for c in sa_inspect(bind).get_columns("users")}
            if not {"role", "status"}.issubset(cols):
                return
            row = self.db.execute(
                text("SELECT role, status FROM users WHERE id = :uid"),
                {"uid": agent_id},
            ).first()
        except SQLAlchemyError:
            return

        if row is not None:
            role, status = str(row[0]).upper(), str(row[1]).lower()
            if role != "AGENT":
                raise CatalogValidationError(
                    f"User '{agent_id}' is not authorized to act as an agent."
                )
            if status != "active":
                raise CatalogValidationError(
                    f"Agent account '{agent_id}' is not active."
                )

    def inquire_bill(self, req: InquiryRequest) -> InquiryResponse:
        info = self.catalog_port.validate_and_get_service(
            biller_id=UUID(req.biller_id),
            service_id=UUID(req.service_id),
            input_fields=req.input_fields,
        )

        inquiry_result = self.biller_port.inquire(
            biller_code=info.biller_code,
            service_code=info.service_code,
            input_fields=req.input_fields,
        )

        service_fee = self.fee_port.calculate_fee(
            biller_id=UUID(req.biller_id),
            service_id=UUID(req.service_id),
            bill_amount=inquiry_result.bill_amount,
        )

        total_amount = inquiry_result.bill_amount + service_fee

        return InquiryResponse(
            biller_id=req.biller_id,
            service_id=req.service_id,
            customer_inputs=req.input_fields,
            bill_amount=inquiry_result.bill_amount,
            service_fee=service_fee,
            total_amount=total_amount,
        )

    def _hash_request(self, req: PayBillRequest) -> str:
        canonical = json.dumps(req.model_dump(mode="json"), sort_keys=True)
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def _persist_transitions(
        self,
        payment: Payment,
        lifecycle: PaymentLifecycle,
        triggered_by: str,
    ) -> None:
        for record in lifecycle.history:
            self.db.add(
                PaymentStateHistory(
                    id=str(uuid.uuid4()),
                    payment_id=payment.id,
                    from_state=record.from_state.value,
                    to_state=record.to_state.value,
                    reason=record.reason,
                    triggered_by=triggered_by,
                    changed_at=record.timestamp,
                )
            )

        payment.state = lifecycle.status.value
        payment.updated_at = self.clock.now()
        lifecycle.history.clear()

    @staticmethod
    def _get_payment_actor(payment: Payment) -> AuditActor:
        """Return the customer or agent who initiated the payment."""
        if payment.agent_id:
            return AuditActor(
                actor_id=payment.agent_id,
                actor_role="AGENT",
            )

        return AuditActor(
            actor_id=payment.customer_id,
            actor_role="CUSTOMER",
        )

    def _audit(
        self,
        payment: Payment,
        action: str,
        amount: Decimal | None,
        reason: str,
    ) -> None:
        if self.audit_service is None:
            return

        self.audit_service.record(
            actor=self._get_payment_actor(payment),
            action=action,
            entity_ref=AuditEntityRef(
                entity_type="PAYMENT",
                entity_id=UUID(payment.id),
            ),
            amount=amount,
            reason=reason,
            metadata={
                "reference": payment.reference,
                "state": payment.state,
                "executed_by": "SYSTEM",
            },
        )

    def _publish_event(self, routing_key: str, payment: Payment) -> None:
        """Publish a payment outcome using the Notifications event contract."""
        if self.event_publisher is None:
            return

        event_types = {
            "payment.completed": "PaymentCompleted",
            "payment.failed": "PaymentFailed",
            "payment.rejected": "PaymentRejected",
        }
        try:
            event_type = event_types[routing_key]
        except KeyError as exc:
            raise ValueError(f"Unsupported payment event routing key: {routing_key}") from exc

        # Stable across repeated publishing attempts for the same payment outcome.
        event_id = str(
            uuid.uuid5(
                uuid.NAMESPACE_URL,
                f"paylink:{payment.id}:{routing_key}",
            )
        )

        self.event_publisher.publish(
            routing_key=routing_key,
            payload={
                # Fields consumed by Notifications.
                # Keep the shared routing-key name for Reconciliation and
                # expose the Notifications class name separately.
                "event_type": routing_key,
                "notification_event_type": event_type,
                "event_id": event_id,
                "payment_id": str(payment.id),
                "user_id": str(payment.customer_id),
                "payment_reference": payment.reference,
                "reason": payment.failure_reason or "Payment failed",
                "funds_returned": routing_key == "payment.failed",
                "funds_held": False,
                # Keep the broader payment data used by other consumers,
                # including the Reconciliation consumer.
                "payment_ref": payment.reference,
                "customer_id": payment.customer_id,
                "agent_id": payment.agent_id,
                "biller_id": payment.biller_id,
                "service_id": payment.service_id,
                "bill_amount": str(payment.bill_amount),
                "service_fee": str(payment.service_fee),
                "total_amount": str(payment.total_amount),
                "agent_commission": str(payment.agent_commission),
                "state": payment.state,
                "failure_reason": payment.failure_reason,
                "occurred_at": self.clock.now().isoformat(),
            },
        )

    def get_callback_timeout(self) -> timedelta:
        if self.config_service is not None:
            try:
                cfg = self.config_service.get_config()
                return timedelta(seconds=cfg.async_callback_timeout_seconds)
            except ValueError:
                pass

        return self.CALLBACK_TIMEOUT

    def get_idempotency_ttl(self) -> timedelta:
        if self.config_service is not None:
            try:
                cfg = self.config_service.get_config()
                return timedelta(hours=cfg.idempotency_retention_hours)
            except ValueError:
                pass

        return self.IDEMPOTENCY_TTL

    def _validate_single_payment_limits(
        self,
        total_amount: Decimal,
    ) -> None:
        if self.config_service is None:
            return

        try:
            cfg = self.config_service.get_config()
        except ValueError:
            return

        if (
            total_amount < cfg.min_single_payment
            or total_amount > cfg.max_single_payment
        ):
            raise AmountMismatchError(
                f"Payment total {total_amount} must be between "
                f"{cfg.min_single_payment} and {cfg.max_single_payment}."
            )

    def pay_bill(
        self,
        idempotency_key: str,
        req: PayBillRequest,
    ) -> PaymentResponse:
        now = self.clock.now()
        req_hash = self._hash_request(req)

        existing_payment = (
            self.db.query(Payment)
            .filter(Payment.idempotency_key == idempotency_key)
            .one_or_none()
        )

        if existing_payment is not None:
            created = existing_payment.created_at
            if created.tzinfo is None:
                created = created.replace(tzinfo=now.tzinfo)
            if now - created <= self.get_idempotency_ttl():
                if existing_payment.request_hash != req_hash:
                    raise IdempotencyConflictError(
                        "Idempotency-Key was already used with a different request payload."
                    )

                return self._to_payment_response(existing_payment)

        info = self.catalog_port.validate_and_get_service(
            biller_id=UUID(req.biller_id),
            service_id=UUID(req.service_id),
            input_fields=req.customer_inputs,
        )

        is_agent = req.agent_id is not None

        service_fee = self.fee_port.calculate_fee(
            biller_id=UUID(req.biller_id),
            service_id=UUID(req.service_id),
            bill_amount=req.bill_amount,
        )

        agent_commission = self.fee_port.calculate_commission(
            fee_amount=service_fee,
            is_agent=is_agent,
        )

        expected_total = req.bill_amount + service_fee

        if req.total_amount != expected_total:
            raise AmountMismatchError(
                f"Expected payment total {expected_total}, got {req.total_amount}."
            )

        self._validate_single_payment_limits(expected_total)

        customer_wallet_id = self._resolve_wallet_id(req.customer_id)

        if req.agent_id:
            self._validate_agent(req.agent_id)
            self._resolve_wallet_id(req.agent_id)

        actor_role = "AGENT" if req.agent_id else "CUSTOMER"
        payment_ref = f"PAY-{uuid.uuid4().hex[:12].upper()}"
        lifecycle = PaymentLifecycle(
            payment_ref=payment_ref,
            clock=self.clock,
        )

        payment = Payment(
            id=str(uuid.uuid4()),
            reference=payment_ref,
            idempotency_key=idempotency_key,
            request_hash=req_hash,
            customer_id=req.customer_id,
            agent_id=req.agent_id,
            biller_id=req.biller_id,
            service_id=req.service_id,
            customer_inputs=req.customer_inputs,
            bill_amount=req.bill_amount,
            service_fee=service_fee,
            total_amount=expected_total,
            agent_commission=agent_commission,
            state=lifecycle.status.value,
            created_at=now,
            updated_at=now,
        )

        self.db.add(payment)
        self.db.flush()

        self.db.add(
            PaymentStateHistory(
                id=str(uuid.uuid4()),
                payment_id=payment.id,
                from_state=None,
                to_state=lifecycle.status.value,
                reason="Payment initiated",
                triggered_by=actor_role,
                changed_at=now,
            )
        )

        # Atomic critical section per customer wallet for Fraud + Balance Hold (Hard Case #4)
        wallet_lock = self._get_wallet_lock(customer_wallet_id)
        with wallet_lock:
            # 1. Fraud & daily limit check (FR-18, FR-19)
            fraud_result = self.fraud_port.check(
                customer_id=UUID(req.customer_id),
                total_amount=expected_total,
            )

            if not fraud_result.passed:
                payment.failure_reason = fraud_result.reason or "Rejected by fraud rules"
                lifecycle.reject(reason=payment.failure_reason)
                self._persist_transitions(
                    payment,
                    lifecycle,
                    triggered_by="FRAUD_ENGINE",
                )
                self._audit(
                    payment,
                    "PAYMENT_REJECTED",
                    expected_total,
                    payment.failure_reason,
                )
                self.db.commit()
                self._publish_event("payment.rejected", payment)
                return self._to_payment_response(payment)

            # 2. Hold wallet funds atomically (Initiated -> FundsHeld or Rejected on insufficient balance)
            try:
                self.wallet_port.hold(
                    wallet_id=customer_wallet_id,
                    amount=expected_total,
                    payment_ref=payment.reference,
                    actor=self._get_payment_actor(payment),
                )
            except InsufficientFundsError as exc:
                payment.failure_reason = str(exc) or "Insufficient wallet balance"
                lifecycle.reject(reason=payment.failure_reason)
                self._persist_transitions(
                    payment,
                    lifecycle,
                    triggered_by="WALLET_GUARD",
                )
                self._audit(
                    payment,
                    "PAYMENT_REJECTED",
                    expected_total,
                    payment.failure_reason,
                )
                self.db.commit()
                self._publish_event("payment.rejected", payment)
                return self._to_payment_response(payment)

            lifecycle.hold_funds(reason="Wallet funds reserved")
            self._persist_transitions(
                payment,
                lifecycle,
                triggered_by="SYSTEM",
            )
            self.db.commit()

        # 3. Dispatch to biller (FundsHeld -> SentToBiller)
        lifecycle.send_to_biller(reason="Dispatching payment to biller gateway")
        self._persist_transitions(
            payment,
            lifecycle,
            triggered_by="SYSTEM",
        )
        self.db.commit()

        biller_res = self.biller_port.pay(
            biller_code=info.biller_code,
            service_code=info.service_code,
            payment_ref=payment.reference,
            amount=payment.bill_amount,
            input_fields=payment.customer_inputs,
        )

        # 4. Handle outcome: CONFIRMED | ACCEPTED | REFUSED | TIMEOUT
        if biller_res.status == BillerPayStatus.CONFIRMED:
            self._complete_payment(
                payment,
                lifecycle,
                "Biller confirmed payment",
                "BILLER_SYNC",
            )

        elif biller_res.status == BillerPayStatus.ACCEPTED:
            # Async biller (TopUpNet) stays in SentToBiller awaiting callback
            payment.updated_at = self.clock.now()
            self.db.commit()

        elif biller_res.status == BillerPayStatus.REFUSED:
            self._fail_and_refund_payment(
                payment,
                lifecycle,
                biller_res.reason or "Biller refused payment",
                "BILLER_SYNC",
            )

        else:  # TIMEOUT
            payment.unknown_since = self.clock.now()
            lifecycle.timeout(reason=biller_res.reason or "Biller gateway timeout")
            self._persist_transitions(
                payment,
                lifecycle,
                triggered_by="SYSTEM",
            )
            self.db.commit()

        return self._to_payment_response(payment)

    def _complete_payment(
        self,
        payment: Payment,
        lifecycle: PaymentLifecycle,
        reason: str,
        triggered_by: str,
    ) -> None:
        customer_wallet_id = self._resolve_wallet_id(payment.customer_id)

        self.wallet_port.capture(
            wallet_id=customer_wallet_id,
            payment_ref=payment.reference,
            actor=self._get_payment_actor(payment),
        )

        if payment.agent_id and payment.agent_commission > Decimal("0.00"):
            agent_wallet_id = self._resolve_wallet_id(payment.agent_id)

            self.wallet_port.credit(
                wallet_id=agent_wallet_id,
                amount=payment.agent_commission,
                reason=f"Agent commission for {payment.reference}",
                payment_ref=payment.reference,
                entry_type="COMMISSION_CREDIT",
                actor=self._get_payment_actor(payment),
            )

        lifecycle.confirm(reason=reason)

        self._persist_transitions(
            payment,
            lifecycle,
            triggered_by=triggered_by,
        )

        self._audit(
            payment,
            "PAYMENT_COMPLETED",
            payment.total_amount,
            reason,
        )

        self.db.commit()
        self._publish_event("payment.completed", payment)

    def _fail_and_refund_payment(
        self,
        payment: Payment,
        lifecycle: PaymentLifecycle,
        reason: str,
        triggered_by: str,
    ) -> None:
        customer_wallet_id = self._resolve_wallet_id(payment.customer_id)
        payment.failure_reason = reason

        lifecycle.refuse(reason=reason)

        self.wallet_port.release(
            wallet_id=customer_wallet_id,
            payment_ref=payment.reference,
            reason=reason,
            actor=self._get_payment_actor(payment),
        )

        lifecycle.release_hold(
            reason="Auto-refunded held wallet funds after biller failure"
        )

        self._persist_transitions(
            payment,
            lifecycle,
            triggered_by=triggered_by,
        )

        self._audit(
            payment,
            "PAYMENT_REFUNDED",
            payment.total_amount,
            reason,
        )

        self.db.commit()
        self._publish_event("payment.failed", payment)

    def apply_biller_result(
        self,
        payment_ref: str,
        status: BillerPayStatus,
        external_ref: str = "",
        payload_json: dict | None = None,
        reason: str | None = None,
    ) -> PaymentResponse:
        """Apply an asynchronous biller result exactly once.

        Locking the payment row prevents concurrent callbacks from both
        observing a non-terminal state and applying duplicate transitions.
        """
        try:
            payment = get_payment_for_update(self.db, payment_ref)

            if payment is None:
                raise PaymentNotFoundError(
                    f"Payment '{payment_ref}' not found."
                )

            is_terminal = payment.state not in (
                PaymentStatus.SENT_TO_BILLER.value,
                PaymentStatus.UNKNOWN.value,
            )

            same_callback = any(
                cb.external_ref == external_ref
                and cb.raw_status == status.value
                for cb in payment.callbacks
                if external_ref
            )

            is_conflicting = (
                payment.state == PaymentStatus.COMPLETED.value
                and status == BillerPayStatus.REFUSED
            ) or (
                payment.state in (
                    PaymentStatus.FAILED.value,
                    PaymentStatus.REFUNDED.value,
                )
                and status == BillerPayStatus.CONFIRMED
            )

            is_duplicate = same_callback or (
                is_terminal and not is_conflicting
            )

            self.db.add(
                BillerCallback(
                    id=str(uuid.uuid4()),
                    payment_id=payment.id,
                    external_ref=external_ref,
                    raw_status=status.value,
                    payload_json=payload_json or {},
                    is_duplicate=is_duplicate,
                    is_conflicting=is_conflicting,
                    received_at=self.clock.now(),
                )
            )

            if is_terminal or is_duplicate:
                self.db.commit()
                return self._to_payment_response(payment)

            lifecycle = PaymentLifecycle(
                payment_ref=payment.reference,
                clock=self.clock,
                initial_status=PaymentStatus(payment.state),
            )

            if status == BillerPayStatus.CONFIRMED:
                self._complete_payment(
                    payment,
                    lifecycle,
                    "Confirmed via asynchronous biller callback",
                    "BILLER_CALLBACK",
                )

            elif status == BillerPayStatus.REFUSED:
                self._fail_and_refund_payment(
                    payment,
                    lifecycle,
                    reason or "Refused via asynchronous biller callback",
                    "BILLER_CALLBACK",
                )
            else:
                self.db.commit()

            return self._to_payment_response(payment)

        except Exception:
            self.db.rollback()
            raise

    def search_payments(
        self,
        reference: str | None = None,
        customer_id: str | None = None,
        agent_id: str | None = None,
        state: str | None = None,
        limit: int = 50,
    ) -> PaymentSearchResponse:
        query = self.db.query(Payment)

        if reference:
            query = query.filter(Payment.reference.ilike(f"%{reference.strip()}%"))
        if customer_id:
            query = query.filter(Payment.customer_id == customer_id.strip())
        if agent_id:
            query = query.filter(Payment.agent_id == agent_id.strip())
        if state:
            query = query.filter(Payment.state == state.strip())

        total = query.count()
        rows = (
            query.order_by(Payment.created_at.desc())
            .limit(max(1, min(limit, 200)))
            .all()
        )

        return PaymentSearchResponse(
            total=total,
            items=[self._to_payment_response(p) for p in rows],
        )

    def get_payment_detail(
        self,
        reference: str,
    ) -> SupportPaymentDetailResponse:
        payment = (
            self.db.query(Payment).filter(Payment.reference == reference).one_or_none()
        )

        if payment is None:
            raise PaymentNotFoundError(f"Payment '{reference}' not found.")

        callbacks = [
            CallbackLogItem(
                external_ref=cb.external_ref,
                raw_status=cb.raw_status,
                is_duplicate=cb.is_duplicate,
                is_conflicting=cb.is_conflicting,
                received_at=cb.received_at,
            )
            for cb in payment.callbacks
        ]

        return SupportPaymentDetailResponse(
            reference=payment.reference,
            state=payment.state,
            bill_amount=payment.bill_amount,
            service_fee=payment.service_fee,
            total_amount=payment.total_amount,
            agent_commission=payment.agent_commission,
            failure_reason=payment.failure_reason,
            created_at=payment.created_at,
            customer_id=payment.customer_id,
            agent_id=payment.agent_id,
            biller_id=payment.biller_id,
            service_id=payment.service_id,
            customer_inputs=payment.customer_inputs or {},
            retry_count=payment.retry_count,
            unknown_since=payment.unknown_since,
            has_conflicting_callback=any(cb.is_conflicting for cb in callbacks),
            state_history=[
                StateHistoryItem(
                    from_state=h.from_state,
                    to_state=h.to_state,
                    reason=h.reason,
                    triggered_by=h.triggered_by,
                    changed_at=h.changed_at,
                )
                for h in payment.state_history
            ],
            callbacks=callbacks,
        )

    def _to_payment_response(
        self,
        payment: Payment,
    ) -> PaymentResponse:
        return PaymentResponse(
            reference=payment.reference,
            state=payment.state,
            bill_amount=payment.bill_amount,
            service_fee=payment.service_fee,
            total_amount=payment.total_amount,
            agent_commission=payment.agent_commission,
            failure_reason=payment.failure_reason,
            created_at=payment.created_at,
        )