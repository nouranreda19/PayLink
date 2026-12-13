from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from uuid import UUID

from app.modules.accounts_wallet.models import User
from app.shared.config import SystemConfig


@dataclass
class FraudContext:
    customer_id: UUID
    total_amount: Decimal
    user: User
    now: datetime
    config: SystemConfig
    spent_today: Decimal
    recent_count: int