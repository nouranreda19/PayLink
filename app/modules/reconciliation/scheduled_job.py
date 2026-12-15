import argparse
import logging
import os
import time
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from app.modules.reconciliation.repository import ReconciliationRepository
from app.modules.reconciliation.scheduler import ReconciliationScheduler
from app.shared.database import SessionLocal

logger = logging.getLogger(__name__)

CAIRO_TIMEZONE = ZoneInfo("Africa/Cairo")


def get_schedule_time() -> tuple[int, int]:

    hour = int(os.getenv("RECONCILIATION_HOUR", "0"))
    minute = int(os.getenv("RECONCILIATION_MINUTE", "0"))

    if not 0 <= hour <= 23:
        raise ValueError("Reconciliation hour must be between 0 and 23")

    if not 0 <= minute <= 59:
        raise ValueError("Reconciliation minute must be between 0 and 59")

    return hour, minute


def get_next_run(
    now: datetime,
    hour: int,
    minute: int,
) -> datetime:

    local_now = now.astimezone(CAIRO_TIMEZONE)

    next_run = local_now.replace(
        hour=hour,
        minute=minute,
        second=0,
        microsecond=0,
    )

    if next_run <= local_now:
        next_run += timedelta(days=1)

    return next_run


def run_reconciliation_job() -> dict[str, int]:

    with SessionLocal() as db:

        repository = ReconciliationRepository(db)

        scheduler = ReconciliationScheduler(repository)

        return scheduler.run_pending_files()


def start_scheduler() -> None:

    hour, minute = get_schedule_time()

    logger.info(
        "Reconciliation scheduler started at %02d:%02d Cairo time",
        hour,
        minute,
    )

    while True:

        next_run = get_next_run(
            datetime.now(UTC),
            hour,
            minute,
        )

        logger.info(
            "Next reconciliation run: %s",
            next_run.isoformat(),
        )

        while True:

            remaining_seconds = (
                next_run.astimezone(UTC) - datetime.now(UTC)
            ).total_seconds()

            if remaining_seconds <= 0:
                break

            time.sleep(min(remaining_seconds, 60))

        try:
            run_reconciliation_job()

        except Exception:
            logger.exception(
                "Scheduled reconciliation job failed"
            )


def main() -> None:

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
    )

    parser = argparse.ArgumentParser(
        description="PayLink reconciliation scheduler"
    )

    parser.add_argument(
        "--once",
        action="store_true",
        help="Run reconciliation immediately and exit",
    )

    args = parser.parse_args()

    if args.once:
        summary = run_reconciliation_job()

        if summary["failed"]:
            raise SystemExit(1)

    else:
        try:
            start_scheduler()

        except KeyboardInterrupt:
            logger.info("Reconciliation scheduler stopped")


if __name__ == "__main__":
    main()