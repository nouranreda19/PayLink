import re
from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator


class WalletBalanceResponse(BaseModel):
    wallet_id: UUID
    available_balance: Decimal
    held_balance: Decimal


class RegisterRequest(BaseModel):
    full_name: str = Field(min_length=1, max_length=150)
    phone_number: str = Field(min_length=7, max_length=20)
    email: str = Field(min_length=5, max_length=254)
    password: str = Field(min_length=8, max_length=128)

    @field_validator("email")
    @classmethod
    def validate_email(cls, value: str) -> str:
        value = value.strip()

        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", value):
            raise ValueError("Invalid email address.")

        return value

    @field_validator("full_name", "phone_number")
    @classmethod
    def strip_whitespace(cls, value: str) -> str:
        return value.strip()


class RegisterResponse(BaseModel):
    user_id: UUID
    wallet_id: UUID
    full_name: str
    phone_number: str
    email: str
    role: str
    verification_level: str


class LoginRequest(BaseModel):
    email: str
    password: str = Field(min_length=1, max_length=128)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user_id: UUID
    role: str


class TopUpRequest(BaseModel):
    amount: Decimal = Field(
        gt=0,
        max_digits=19,
        decimal_places=2,
    )
    method: str

    @field_validator("method")
    @classmethod
    def validate_method(cls, value: str) -> str:
        value = value.strip().upper()

        if value not in {"CARD", "AGENT_CASH"}:
            raise ValueError("Method must be CARD or AGENT_CASH.")

        return value


class TopUpResponse(BaseModel):
    status: str
    reason: str | None = None


class WalletTransactionItem(BaseModel):
    entry_id: UUID
    entry_type: str
    available_delta: Decimal
    held_delta: Decimal
    reason: str
    created_at: datetime
    payment_id: UUID | None = None


class WalletTransactionHistoryResponse(BaseModel):
    wallet_id: UUID
    transactions: list[WalletTransactionItem]
    limit: int
    offset: int

class VerificationUpgradeRequest(BaseModel):
    reason: str = Field(min_length=1, max_length=255)

    @field_validator("reason")
    @classmethod
    def validate_reason(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Reason is required.")
        return value


class VerificationUpgradeResponse(BaseModel):
    user_id: UUID
    verification_level: str

class AccountActionRequest(BaseModel):
    reason: str = Field(min_length=1, max_length=255)

    @field_validator("reason")
    @classmethod
    def validate_reason(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Reason is required.")
        return value


class AccountActionResponse(BaseModel):
    user_id: UUID
    status: str