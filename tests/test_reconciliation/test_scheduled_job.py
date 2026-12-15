from datetime import UTC, datetime
from unittest.mock import Mock

import pytest

from app.modules.reconciliation import scheduled_job
from app.modules.reconciliation.scheduled_job import (
    CAIRO_TIMEZONE,
    get_next_run,
    get_schedule_time,
)


def test_default_schedule_time(monkeypatch):

    monkeypatch.delenv(
        "RECONCILIATION_HOUR",
        raising=False,
    )

    monkeypatch.delenv(
        "RECONCILIATION_MINUTE",
        raising=False,
    )

    assert get_schedule_time() == (0, 0)


def test_custom_schedule_time(monkeypatch):

    monkeypatch.setenv("RECONCILIATION_HOUR", "2")
    monkeypatch.setenv("RECONCILIATION_MINUTE", "30")

    assert get_schedule_time() == (2, 30)


@pytest.mark.parametrize("hour", ["-1", "24"])
def test_invalid_schedule_hour(monkeypatch, hour):

    monkeypatch.setenv("RECONCILIATION_HOUR", hour)
    monkeypatch.setenv("RECONCILIATION_MINUTE", "0")

    with pytest.raises(ValueError):
        get_schedule_time()


@pytest.mark.parametrize("minute", ["-1", "60"])
def test_invalid_schedule_minute(monkeypatch, minute):

    monkeypatch.setenv("RECONCILIATION_HOUR", "0")
    monkeypatch.setenv("RECONCILIATION_MINUTE", minute)

    with pytest.raises(ValueError):
        get_schedule_time()


def test_next_run_same_day():

    now = datetime(
        2026, 12, 15, 10, 0,
        tzinfo=CAIRO_TIMEZONE,
    )

    result = get_next_run(now, 23, 0)

    assert result == datetime(
        2026, 12, 15, 23, 0,
        tzinfo=CAIRO_TIMEZONE,
    )


def test_next_run_following_day():

    now = datetime(
        2026, 12, 15, 15, 0,
        tzinfo=CAIRO_TIMEZONE,
    )

    result = get_next_run(now, 0, 0)

    assert result == datetime(
        2026, 12, 16, 0, 0,
        tzinfo=CAIRO_TIMEZONE,
    )


def test_next_run_at_exact_schedule_time():

    now = datetime(
        2026, 12, 15, 0, 0,
        tzinfo=CAIRO_TIMEZONE,
    )

    result = get_next_run(now, 0, 0)

    assert result == datetime(
        2026, 12, 16, 0, 0,
        tzinfo=CAIRO_TIMEZONE,
    )


def test_next_run_converts_utc_to_cairo():

    now = datetime(
        2026, 12, 15, 20, 0,
        tzinfo=UTC,
    )

    result = get_next_run(now, 0, 0)

    assert result == datetime(
        2026, 12, 16, 0, 0,
        tzinfo=CAIRO_TIMEZONE,
    )


def test_run_reconciliation_job(monkeypatch):

    session_factory = Mock()

    context_manager = Mock()
    context_manager.__enter__ = Mock()
    context_manager.__exit__ = Mock(return_value=False)

    session_factory.return_value = context_manager

    db = context_manager.__enter__.return_value

    repository_class = Mock()
    scheduler_class = Mock()

    expected_summary = {
        "total": 2,
        "processed": 2,
        "failed": 0,
    }

    scheduler_class.return_value.run_pending_files.return_value = (
        expected_summary
    )

    monkeypatch.setattr(
        scheduled_job,
        "SessionLocal",
        session_factory,
    )

    monkeypatch.setattr(
        scheduled_job,
        "ReconciliationRepository",
        repository_class,
    )

    monkeypatch.setattr(
        scheduled_job,
        "ReconciliationScheduler",
        scheduler_class,
    )

    result = scheduled_job.run_reconciliation_job()

    assert result == expected_summary

    repository_class.assert_called_once_with(db)

    scheduler_class.assert_called_once_with(
        repository_class.return_value
    )

    context_manager.__exit__.assert_called_once()