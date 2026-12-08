
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.modules.accounts_wallet.api.schemas import (
    WalletBalanceResponse,
    WalletResponse,
)
from app.modules.accounts_wallet.service.wallet_service import WalletService
from app.shared.database import get_db
from app.shared.ports.wallet_port import WalletNotFoundError

router = APIRouter(prefix="/wallets", tags=["Wallets"])


def get_wallet_service(
    db: Session = Depends(get_db),  # noqa: B008
) -> WalletService:
    return WalletService(db)


@router.post(
    "",
    response_model=WalletResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_wallet(
    service: WalletService = Depends(get_wallet_service),  # noqa: B008
):
    wallet = service.create_wallet()
    service.db.commit()
    return wallet


@router.get(
    "/{wallet_id}/balance",
    response_model=WalletBalanceResponse,
)
def get_wallet_balance(
    wallet_id: UUID,
    service: WalletService = Depends(get_wallet_service),  # noqa: B008
):
    try:
        balances = service.get_balances(wallet_id)

        return WalletBalanceResponse(
            wallet_id=wallet_id,
            available_balance=balances.available,
            held_balance=balances.held,
        )

    except WalletNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
