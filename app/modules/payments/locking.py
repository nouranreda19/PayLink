from sqlalchemy.orm import Session

from app.modules.payments.models import Payment


def get_payment_for_update(
    db: Session,
    payment_ref: str,
) -> Payment | None:
    """Load the latest payment state with a SQL Server update lock."""

    query = db.query(Payment).filter(
        Payment.reference == payment_ref
    )

    if db.get_bind().dialect.name == "mssql":
        query = query.with_hint(
            Payment,
            "WITH (UPDLOCK, ROWLOCK)",
            dialect_name="mssql",
        )

    return query.populate_existing().one_or_none()