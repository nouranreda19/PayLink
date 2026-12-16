
from datetime import UTC, date, datetime
from decimal import Decimal
from unittest.mock import Mock

from app.modules.reporting.service import DailyTotalsService


def test_daily_totals_for_completed_payments():
    repository = Mock()

    repository.get_completed_totals.return_value = {
        "payment_count": 2,
        "payment_amount": Decimal("300.00"),
        "fees_earned": Decimal("5.00"),
        "commissions_paid": Decimal("1.00"),
    }

    repository.get_failures_by_biller.return_value = [
        {
            "biller_id": "biller-1",
            "biller_code": "AQUA_CO",
            "biller_name": "AquaCo",
            "failure_count": 1,
        }
    ]

    service = DailyTotalsService(repository)

    report = service.get_daily_totals(date(2026, 12, 15))

    assert report["payment_count"] == 2
    assert report["payment_amount"] == Decimal("300.00")
    assert report["fees_earned"] == Decimal("5.00")
    assert report["commissions_paid"] == Decimal("1.00")


def test_daily_totals_include_failures_by_biller():
    repository = Mock()

    repository.get_completed_totals.return_value = {
        "payment_count": 0,
        "payment_amount": Decimal("0.00"),
        "fees_earned": Decimal("0.00"),
        "commissions_paid": Decimal("0.00"),
    }

    repository.get_failures_by_biller.return_value = [
        {
            "biller_id": "biller-1",
            "biller_code": "AQUA_CO",
            "biller_name": "AquaCo",
            "failure_count": 1,
        }
    ]

    service = DailyTotalsService(repository)

    report = service.get_daily_totals(date(2026, 12, 15))

    assert report["failures_by_biller"][0]["biller_name"] == "AquaCo"
    assert report["failures_by_biller"][0]["failure_count"] == 1
    assert report["total_failures"] == 1


def test_daily_totals_for_day_without_payments():
    repository = Mock()

    repository.get_completed_totals.return_value = {
        "payment_count": 0,
        "payment_amount": Decimal("0.00"),
        "fees_earned": Decimal("0.00"),
        "commissions_paid": Decimal("0.00"),
    }

    repository.get_failures_by_biller.return_value = []

    service = DailyTotalsService(repository)

    report = service.get_daily_totals(date(2026, 12, 15))

    assert report["payment_count"] == 0
    assert report["payment_amount"] == Decimal("0.00")
    assert report["fees_earned"] == Decimal("0.00")
    assert report["commissions_paid"] == Decimal("0.00")
    assert report["total_failures"] == 0


def test_daily_totals_use_cairo_calendar_day():
    repository = Mock()

    repository.get_completed_totals.return_value = {
        "payment_count": 0,
        "payment_amount": Decimal("0.00"),
        "fees_earned": Decimal("0.00"),
        "commissions_paid": Decimal("0.00"),
    }

    repository.get_failures_by_biller.return_value = []

    service = DailyTotalsService(repository)

    report = service.get_daily_totals(date(2026, 12, 15))

    expected_start = datetime(2026, 12, 14, 22, 0, tzinfo=UTC)
    expected_end = datetime(2026, 12, 15, 22, 0, tzinfo=UTC)

    repository.get_completed_totals.assert_called_once_with(
        expected_start,
        expected_end,
    )

    repository.get_failures_by_biller.assert_called_once_with(
        expected_start,
        expected_end,
    )

    assert report["date"] == date(2026, 12, 15)
