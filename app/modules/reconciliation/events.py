from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5


def reconciliation_completion_id(file_id: str) -> str:
    normalized_id = str(UUID(file_id))

    return str(
        uuid5(
            NAMESPACE_URL,
            f"paylink:reconciliation.completed:{normalized_id}",
        )
    )


@dataclass(frozen=True)
class SettlementFileReceived:
    settlement_file_id: str

    event_id: str = field(
        default_factory=lambda: str(uuid4())
    )

    occurred_at: str = field(
        default_factory=lambda: datetime.now(UTC).isoformat()
    )

    def to_dict(self) -> dict:
        return {
            "event_type": "SettlementFileReceived",
            **asdict(self),
        }


@dataclass(frozen=True)
class ReconciliationCompleted:
    settlement_file_id: str
    total_payments: int
    matched: int
    discrepancies: int

    event_id: str = field(
        default_factory=lambda: str(uuid4())
    )

    occurred_at: str = field(
        default_factory=lambda: datetime.now(UTC).isoformat()
    )

    def to_dict(self) -> dict:
        return {
            "event_type": "ReconciliationCompleted",
            **asdict(self),
        }