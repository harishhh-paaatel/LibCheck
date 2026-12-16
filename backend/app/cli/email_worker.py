"""The background worker. Run it next to the API:

    python -m app.cli.email_worker              # keeps running, one pass every interval
    python -m app.cli.email_worker --once       # one pass, then exit (cron, tests)

One pass does three things, each in its own transactions:
  1. expire uncollected reservation holds (the copy moves to the next person),
  2. queue 'due soon' and 'overdue' reminders (never twice for the same thing),
  3. send waiting emails from the outbox (retrying failures up to the limit).
Run only ONE worker at a time.
"""

import argparse
import logging
import sys
import time

from app.db import Database
from app.models.base import utcnow
from app.services import email as email_service
from app.services import reservations
from app.services.mailer import make_sender
from app.settings import Settings, get_settings

logger = logging.getLogger("libcheck.worker")


def run_once(settings: Settings, database: Database, sender=None) -> dict:
    sender = sender or make_sender(settings)
    now = utcnow()
    with database.write_session() as db:
        expired = reservations.sweep_expired_holds(db, settings, now)
    with database.write_session() as db:
        reminders = email_service.enqueue_reminders(db, settings, now)
    delivery = email_service.deliver_pending(database, settings, sender)
    return {
        "holds_expired": expired,
        "due_soon_queued": reminders["due_soon"],
        "overdue_queued": reminders["overdue"],
        "emails_sent": delivery.sent,
        "emails_retry_later": delivery.retry_later,
        "emails_failed": delivery.gave_up,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="LibCheck background worker (email + holds).")
    parser.add_argument("--once", action="store_true", help="run one pass and exit")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    settings = get_settings()
    database = Database(settings.database_url, settings.sqlite_busy_timeout_ms)
    try:
        while True:
            try:
                logger.info("worker pass: %s", run_once(settings, database))
            except Exception:  # a bad pass must not kill the worker
                logger.exception("worker pass failed")
                if args.once:
                    return 1
            if args.once:
                return 0
            time.sleep(settings.worker_interval_seconds)
    finally:
        database.dispose()


if __name__ == "__main__":
    sys.exit(main())
