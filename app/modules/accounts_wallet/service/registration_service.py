
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.modules.accounts_wallet.api.schemas import RegisterRequest
from app.modules.accounts_wallet.models import User, Wallet
from app.shared.clock import Clock
from app.shared.security.password import hash_password


class EmailAlreadyExistsError(Exception):
    """Raised when the email is already registered."""


class PhoneAlreadyExistsError(Exception):
    """Raised when the phone number is already registered."""


class RegistrationService:
    def __init__(self, db: Session, clock: Clock) -> None:
        self.db = db
        self.clock = clock

    def register(self, data: RegisterRequest) -> tuple[User, Wallet]:
        existing_user = (
            self.db.query(User)
            .filter(
                (User.email == data.email)
                | (User.phone_number == data.phone_number)
            )
            .first()
        )

        if existing_user is not None:
            if existing_user.email == data.email:
                raise EmailAlreadyExistsError

            raise PhoneAlreadyExistsError

        now = self.clock.now()

        user = User(
            full_name=data.full_name,
            phone_number=data.phone_number,
            email=data.email,
            password_hash=hash_password(data.password),
            role="CUSTOMER",
            verification_level="basic",
            status="ACTIVE",
            created_at=now,
        )

        wallet = Wallet(
            user=user,
            currency="EGP",
            created_at=now,
        )

        try:
            self.db.add(user)
            self.db.add(wallet)
            self.db.commit()
            self.db.refresh(user)
            self.db.refresh(wallet)

        except IntegrityError:
            self.db.rollback()

            existing_user = (
                self.db.query(User)
                .filter(
                    (User.email == data.email)
                    | (User.phone_number == data.phone_number)
                )
                .first()
            )

            if existing_user is not None:
                if existing_user.email == data.email:
                    raise EmailAlreadyExistsError from None

                raise PhoneAlreadyExistsError from None

            raise

        except Exception:
            self.db.rollback()
            raise

        return user, wallet
