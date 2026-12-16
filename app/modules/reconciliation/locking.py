from collections.abc import Iterator
from contextlib import contextmanager
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.engine import Engine


class SettlementLockError(RuntimeError):
    """The settlement processing lock could not be acquired or released."""


@contextmanager
def settlement_file_lock(
    engine: Engine, file_id: str, timeout_ms: int = 10000
) -> Iterator[None]:
    """Hold a SQL Server application lock on a dedicated connection."""
    resource = f"paylink:settlement:{UUID(file_id)}"
    if timeout_ms < 0:
        raise ValueError("Lock timeout must be non-negative")
    if engine.dialect.name != "mssql":
        raise SettlementLockError("Settlement locking requires SQL Server")

    with engine.connect() as connection:
        try:
            result = connection.execute(
                text(
                    "DECLARE @result int; "
                    "EXEC @result = sp_getapplock "
                    "@Resource=:resource, @LockMode='Exclusive', "
                    "@LockOwner='Session', @LockTimeout=:timeout, "
                    "@DbPrincipal='public'; SELECT @result;"
                ),
                {"resource": resource, "timeout": timeout_ms},
            ).scalar_one()
            if result < 0:
                raise SettlementLockError(f"Settlement lock acquisition failed: {result}")
            connection.commit()
        except BaseException:
            connection.invalidate()
            raise

        try:
            yield
        finally:
            try:
                result = connection.execute(
                    text(
                        "DECLARE @result int; "
                        "EXEC @result = sp_releaseapplock "
                        "@Resource=:resource, @LockOwner='Session', "
                        "@DbPrincipal='public'; SELECT @result;"
                    ),
                    {"resource": resource},
                ).scalar_one()
                if result < 0:
                    raise SettlementLockError(f"Settlement lock release failed: {result}")
                connection.commit()
            except BaseException:
                connection.invalidate()
                raise
