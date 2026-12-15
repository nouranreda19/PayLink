from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from uuid import uuid4


@dataclass(frozen=True)
class SettlementFileReceived:
    settlement_file_id: str

    def to_dict(self) -> dict:
        return {
            "event_id": str(uuid4()),
            "event_type": "SettlementFileReceived",
            "occurred_at": datetime.now(UTC).isoformat(),
            **asdict(self),
        }


@dataclass(frozen=True)
class ReconciliationCompleted:
    settlement_file_id: str
    total_payments: int
    matched: int
    discrepancies: int

    def to_dict(self) -> dict:
        return {
            "event_id": str(uuid4()),
            "event_type": "ReconciliationCompleted",
            "occurred_at": datetime.now(UTC).isoformat(),
            **asdict(self),
        }