from uuid import uuid4

import pytest
from sqlalchemy import text

from app.modules.reconciliation.locking import (
    SettlementLockError,
    settlement_file_lock,
)
from app.shared.database import engine


@pytest.fixture
def sqlserver_engine():
    expected = "PayLink_WalletConcurrencyTest"

    if engine.dialect.name != "mssql" or engine.url.database != expected:
        pytest.skip("Requires dedicated SQL Server concurrency database")

    with engine.connect() as connection:
        if connection.execute(text("SELECT DB_NAME()")).scalar_one() != expected:
            pytest.skip("Incorrect test database")

    return engine


def test_same_file_cannot_be_locked_twice(sqlserver_engine):
    file_id = str(uuid4())

    with (
        settlement_file_lock(sqlserver_engine, file_id),
        pytest.raises(SettlementLockError, match="acquisition failed: -1"),
        settlement_file_lock(sqlserver_engine, file_id, timeout_ms=100),
    ):
        pytest.fail("Second connection acquired the same lock")

    with settlement_file_lock(sqlserver_engine, file_id, timeout_ms=100):
        pass


def test_different_files_can_be_locked(sqlserver_engine):
    with (
        settlement_file_lock(sqlserver_engine, str(uuid4())),
        settlement_file_lock(sqlserver_engine, str(uuid4()), timeout_ms=100),
    ):
        pass


def test_lock_released_after_exception(sqlserver_engine):
    file_id = str(uuid4())

    with (
        pytest.raises(RuntimeError, match="Simulated processing failure"),
        settlement_file_lock(sqlserver_engine, file_id),
    ):
        raise RuntimeError("Simulated processing failure")

    with settlement_file_lock(sqlserver_engine, file_id, timeout_ms=100):
        pass