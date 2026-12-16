
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

CAIRO_TIMEZONE = ZoneInfo("Africa/Cairo")


class DailyTotalsService:
    def __init__(self, repository):
        self.repository = repository

    def get_daily_totals(self, report_date: date) -> dict:
        start = datetime.combine(
            report_date,
            time.min,
            tzinfo=CAIRO_TIMEZONE,
        ).astimezone(UTC)

        end = datetime.combine(
            report_date + timedelta(days=1),
            time.min,
            tzinfo=CAIRO_TIMEZONE,
        ).astimezone(UTC)

        completed_totals = self.repository.get_completed_totals(
            start,
            end,
        )

        failures_by_biller = self.repository.get_failures_by_biller(
            start,
            end,
        )

        total_failures = sum(
            biller["failure_count"]
            for biller in failures_by_biller
        )

        return {
            "date": report_date,
            "payment_count": completed_totals["payment_count"],
            "payment_amount": completed_totals["payment_amount"],
            "fees_earned": completed_totals["fees_earned"],
            "commissions_paid": completed_totals["commissions_paid"],
            "total_failures": total_failures,
            "failures_by_biller": failures_by_biller,
        }
