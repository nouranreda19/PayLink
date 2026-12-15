
import uuid
from dataclasses import dataclass, field


def _new_event_id() -> str:
    return str(uuid.uuid4())


@dataclass(frozen=True, slots=True)
class PaymentCompleted:
    payment_id: str
    user_id: str
    payment_reference: str
    event_id: str = field(default_factory=_new_event_id)


@dataclass(frozen=True, slots=True)
class PaymentFailed:
    payment_id: str
    user_id: str
    payment_reference: str
    reason: str
    funds_returned: bool
    event_id: str = field(default_factory=_new_event_id)


@dataclass(frozen=True, slots=True)
class PaymentRejected:
    payment_id: str
    user_id: str
    payment_reference: str
    reason: str
    funds_held: bool = False
    event_id: str = field(default_factory=_new_event_id)


PaymentEvent = PaymentCompleted | PaymentFailed | PaymentRejected
