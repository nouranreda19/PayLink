
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class WalletResponse(BaseModel):
    id: UUID
    available_balance: Decimal
    held_balance: Decimal

    model_config = ConfigDict(from_attributes=True)


class WalletBalanceResponse(BaseModel):
    wallet_id: UUID
    available_balance: Decimal
    held_balance: Decimal
