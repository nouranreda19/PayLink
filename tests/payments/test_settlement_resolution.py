from unittest.mock import Mock

import pytest

from app.modules.payments.commands import ResolveSettlementPaymentCommand
from app.modules.payments.service import PaymentService
from app.modules.payments.state_machine import PaymentStatus


@pytest.mark.parametrize("confirmed", [True, False])
def test_resolve_unknown_payment(confirmed):
    service = Mock(spec=PaymentService)
    service.db = Mock()
    service.clock = Mock()

    payment = Mock()
    payment.reference = "PAY-001"
    payment.state = PaymentStatus.UNKNOWN.value

    query = service.db.query.return_value.filter.return_value
    query.populate_existing.return_value.one_or_none.return_value = payment

    command = ResolveSettlementPaymentCommand(
        service=service,
        payment_ref=payment.reference,
        confirmed=confirmed,
    )

    command.execute()

    if confirmed:
        service._complete_payment.assert_called_once()
        service._fail_and_refund_payment.assert_not_called()
    else:
        service._fail_and_refund_payment.assert_called_once()
        service._complete_payment.assert_not_called()


@pytest.mark.parametrize(
    "state",
    [
        PaymentStatus.COMPLETED,
        PaymentStatus.FAILED,
        PaymentStatus.REFUNDED,
        PaymentStatus.REJECTED,
        PaymentStatus.SENT_TO_BILLER,
    ],
)
def test_ignore_non_unknown_payment(state):
    service = Mock(spec=PaymentService)
    service.db = Mock()
    service.clock = Mock()

    payment = Mock()
    payment.reference = "PAY-001"
    payment.state = state.value

    query = service.db.query.return_value.filter.return_value
    query.populate_existing.return_value.one_or_none.return_value = payment

    command = ResolveSettlementPaymentCommand(
        service=service,
        payment_ref=payment.reference,
        confirmed=True,
    )

    command.execute()

    service._complete_payment.assert_not_called()
    service._fail_and_refund_payment.assert_not_called()

def test_release_lock_when_payment_already_completed():
    service = Mock(spec=PaymentService)
    service.db = Mock()
    service.clock = Mock()

    payment = Mock()
    payment.reference = "PAY-001"
    payment.state = PaymentStatus.COMPLETED.value

    query = service.db.query.return_value.filter.return_value
    query.populate_existing.return_value.one_or_none.return_value = payment

    command = ResolveSettlementPaymentCommand(
        service=service,
        payment_ref=payment.reference,
        confirmed=True,
    )

    command.execute()

    service.db.rollback.assert_called_once()
    service._complete_payment.assert_not_called()
    service._fail_and_refund_payment.assert_not_called()


def test_release_lock_when_resolution_fails():
    service = Mock(spec=PaymentService)
    service.db = Mock()
    service.clock = Mock()

    payment = Mock()
    payment.reference = "PAY-001"
    payment.state = PaymentStatus.UNKNOWN.value

    query = service.db.query.return_value.filter.return_value
    query.populate_existing.return_value.one_or_none.return_value = payment

    service._complete_payment.side_effect = RuntimeError(
        "Settlement resolution failed"
    )

    command = ResolveSettlementPaymentCommand(
        service=service,
        payment_ref=payment.reference,
        confirmed=True,
    )

    with pytest.raises(RuntimeError, match="Settlement resolution failed"):
        command.execute()

    service.db.rollback.assert_called_once()
    service._fail_and_refund_payment.assert_not_called()