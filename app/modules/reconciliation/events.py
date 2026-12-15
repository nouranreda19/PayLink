from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from uuid import uuid4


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