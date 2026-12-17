from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.integrations.top_up.simulator import SimulatedTopUpAdapter
from app.modules.accounts_wallet.api.schemas import (
    LoginRequest,
    RegisterRequest,
    RegisterResponse,
    TokenResponse,
    TopUpRequest,
    TopUpResponse,
    VerificationUpgradeRequest,
    VerificationUpgradeResponse,
    WalletBalanceResponse,
    WalletTransactionHistoryResponse,
    WalletTransactionItem,
)
from app.modules.accounts_wallet.models import User
from app.modules.accounts_wallet.repo.wallet_adapter import WalletAdapter
from app.modules.accounts_wallet.service.registration_service import (
    EmailAlreadyExistsError,
    PhoneAlreadyExistsError,
    RegistrationService,
)
from app.modules.accounts_wallet.service.top_up_service import TopUpService
from app.modules.accounts_wallet.service.verification_service import (
    InvalidVerificationLevelError,
    UserAlreadyVerifiedError,
    UserNotFoundError,
    VerificationService,
)
from app.modules.audit.repo.audit_adapter import AuditAdapter
from app.shared.clock import SystemClock
from app.shared.database import get_db
from app.shared.ports.audit_service import AuditActor
from app.shared.ports.top_up_port import TopUpMethod
from app.shared.ports.wallet_port import WalletNotFoundError
from app.shared.security.dependencies import get_current_user, require_roles
from app.shared.security.jwt import create_access_token
from app.shared.security.password import verify_password

router = APIRouter(prefix="/api/v1/wallet", tags=["wallet"])
auth_router = APIRouter(prefix="/api/v1/auth", tags=["authentication"])
admin_router = APIRouter(prefix="/api/v1/admin/users", tags=["admin"])



def get_wallet_adapter(
    db: Annotated[Session, Depends(get_db)],
) -> WalletAdapter:
    return WalletAdapter(db=db, clock=SystemClock())


def get_top_up_service(
    db: Annotated[Session, Depends(get_db)],
) -> TopUpService:
    clock = SystemClock()
    wallet = WalletAdapter(db=db, clock=clock)
    audit = AuditAdapter(db=db, clock=clock)

    return TopUpService(
        db=db,
        clock=clock,
        top_up_port=SimulatedTopUpAdapter(),
        wallet_port=wallet,
        audit_service=audit,
    )

def get_verification_service(
    db: Annotated[Session, Depends(get_db)],
) -> VerificationService:
    return VerificationService(
        db=db,
        audit_service=AuditAdapter(
            db=db,
            clock=SystemClock(),
        ),
    )


@auth_router.post(
    "/register",
    response_model=RegisterResponse,
    status_code=status.HTTP_201_CREATED,
)
def register(
    request: RegisterRequest,
    db: Annotated[Session, Depends(get_db)],
) -> RegisterResponse:
    try:
        user, wallet = RegistrationService(
            db=db,
            clock=SystemClock(),
        ).register(request)

    except EmailAlreadyExistsError:
        raise HTTPException(
            status_code=409,
            detail="Email is already registered.",
        ) from None

    except PhoneAlreadyExistsError:
        raise HTTPException(
            status_code=409,
            detail="Phone number is already registered.",
        ) from None

    return RegisterResponse(
        user_id=UUID(user.id),
        wallet_id=UUID(wallet.id),
        full_name=user.full_name,
        phone_number=user.phone_number,
        email=user.email,
        role=user.role,
        verification_level=user.verification_level,
    )


@auth_router.post("/login", response_model=TokenResponse)
def login(
    request: LoginRequest,
    db: Annotated[Session, Depends(get_db)],
) -> TokenResponse:
    user = (
        db.query(User)
        .filter(User.email == request.email.strip())
        .first()
    )

    if user is None or not verify_password(
        request.password,
        user.password_hash,
    ):
        raise HTTPException(
            status_code=401,
            detail="Invalid email or password.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if user.status != "ACTIVE":
        raise HTTPException(
            status_code=403,
            detail="Account is not active.",
        )

    token = create_access_token(
        {"sub": user.id, "role": user.role}
    )

    return TokenResponse(
        access_token=token,
        user_id=UUID(user.id),
        role=user.role,
    )


@router.get(
    "/{wallet_id}/balance",
    response_model=WalletBalanceResponse,
)
def get_wallet_balance(
    wallet_id: UUID,
    wallet: Annotated[WalletAdapter, Depends(get_wallet_adapter)],
    current_user: Annotated[User, Depends(get_current_user)],
) -> WalletBalanceResponse:
    if current_user.role not in {"ADMIN", "SUPPORT"} and (
        current_user.wallet is None
        or current_user.wallet.id != str(wallet_id)
    ):
        raise HTTPException(
            status_code=403,
            detail="You can only view your own wallet.",
        )

    try:
        balances = wallet.get_balances(wallet_id)

        return WalletBalanceResponse(
            wallet_id=wallet_id,
            available_balance=balances.available,
            held_balance=balances.held,
        )

    except WalletNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail=str(exc),
        ) from exc


@router.get(
    "/transactions",
    response_model=WalletTransactionHistoryResponse,
)
def get_wallet_transaction_history(
    wallet: Annotated[WalletAdapter, Depends(get_wallet_adapter)],
    current_user: Annotated[User, Depends(get_current_user)],
    limit: int = 50,
    offset: int = 0,
) -> WalletTransactionHistoryResponse:
    """Return the authenticated user's own wallet ledger entries."""

    if limit < 1 or limit > 100:
        raise HTTPException(
            status_code=422,
            detail="Limit must be between 1 and 100.",
        )

    if offset < 0:
        raise HTTPException(
            status_code=422,
            detail="Offset cannot be negative.",
        )

    if current_user.wallet is None:
        raise HTTPException(
            status_code=404,
            detail="Wallet not found.",
        )

    wallet_id = UUID(current_user.wallet.id)

    try:
        entries = wallet.get_transaction_history(
            wallet_id,
            limit=limit,
            offset=offset,
        )

    except WalletNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail=str(exc),
        ) from exc

    return WalletTransactionHistoryResponse(
        wallet_id=wallet_id,
        transactions=[
            WalletTransactionItem(
                entry_id=UUID(entry.id),
                entry_type=entry.entry_type,
                available_delta=entry.available_delta,
                held_delta=entry.held_delta,
                reason=entry.reason,
                created_at=entry.created_at,
                payment_id=(
                    UUID(entry.payment_id)
                    if entry.payment_id
                    else None
                ),
            )
            for entry in entries
        ],
        limit=limit,
        offset=offset,
    )


@router.post("/top-up", response_model=TopUpResponse)
def top_up_wallet(
    request: TopUpRequest,
    current_user: Annotated[
        User,
        Depends(require_roles("CUSTOMER", "AGENT")),
    ],
    service: Annotated[TopUpService, Depends(get_top_up_service)],
) -> TopUpResponse:
    if current_user.wallet is None:
        raise HTTPException(
            status_code=404,
            detail="Wallet not found.",
        )

    try:
        result = service.top_up(
            wallet_id=UUID(current_user.wallet.id),
            amount=request.amount,
            method=TopUpMethod(request.method),
            actor=AuditActor(
                actor_id=current_user.id,
                actor_role=current_user.role,
            ),
        )

    except WalletNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail=str(exc),
        ) from exc

    return TopUpResponse(
        status=result.status.value,
        reason=result.reason,
    )

@admin_router.post(
    "/{user_id}/verification/upgrade",
    response_model=VerificationUpgradeResponse,
)
def upgrade_user_to_verified(
    user_id: UUID,
    request: VerificationUpgradeRequest,
    db: Annotated[Session, Depends(get_db)],
    admin: Annotated[
        User,
        Depends(require_roles("ADMIN")),
    ],
) -> VerificationUpgradeResponse:
    service = get_verification_service(db)

    try:
        user = service.upgrade_to_verified(
            user_id=user_id,
            actor=AuditActor(
                actor_id=str(admin.id),
                actor_role=admin.role,
            ),
            reason=request.reason,
        )

    except UserNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail=str(exc),
        ) from exc

    except (
        UserAlreadyVerifiedError,
        InvalidVerificationLevelError,
    ) as exc:
        raise HTTPException(
            status_code=409,
            detail=str(exc),
        ) from exc

    return VerificationUpgradeResponse(
        user_id=UUID(user.id),
        verification_level=user.verification_level,
    )