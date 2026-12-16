"""Email outbox: queue emails inside the action's transaction, send them from the worker.

Nothing in this file is called while a request waits for a mail server. Sending only happens
in `deliver_pending`, which is run by the worker command, so an email problem cannot break a
loan, a return, or anything else a user does.
"""

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import Database
from app.models.base import utcnow
from app.models.email import EmailOutbox
from app.models.loan import Loan
from app.services import audit
from app.services.mailer import Sender
from app.settings import Settings

logger = logging.getLogger("libcheck.email")


def rupees(paise: int) -> str:
    """Integer paise -> 'Rs 5.00' without floats."""
    return f"Rs {paise // 100}.{paise % 100:02d}"


def _day(moment: datetime) -> str:
    return moment.strftime("%d %b %Y")


# -------------------------------------------------------------------- queueing


def queue(
    db: Session, *, kind: str, to_email: str, subject: str, body: str, dedupe_key: str
) -> EmailOutbox | None:
    """Add one email to the outbox. Part of the CALLER's transaction: it is saved or rolled
    back together with the action. Returns None if the same email is already queued.

    It runs in a SAVEPOINT and never raises: even a bug in this file cannot make a loan or
    return fail. (Worst case the notification is lost and an error is logged.)
    """
    try:
        if db.scalar(select(EmailOutbox.id).where(EmailOutbox.dedupe_key == dedupe_key)):
            return None
        with db.begin_nested():
            entry = EmailOutbox(
                kind=kind, to_email=to_email, subject=subject, body=body, dedupe_key=dedupe_key
            )
            db.add(entry)
            db.flush()
            audit.record(
                db, actor_id=None, action="email.queued", entity_type="email_outbox",
                entity_id=entry.id, after={"kind": kind, "to_email": to_email},
            )  # fmt: skip
        return entry
    except Exception:
        logger.exception("Could not queue %s email %s", kind, dedupe_key)
        return None


def queue_loan_issued(db: Session, user, book_title: str, loan_id: int, due_at: datetime):
    return queue(
        db,
        kind="loan_issued",
        to_email=user.email,
        subject=f"You borrowed: {book_title}",
        body=(
            f'Hello {user.name},\n\nYou borrowed "{book_title}".\n'
            f"It is due back on {_day(due_at)}.\n\nLibCheck"
        ),
        dedupe_key=f"loan_issued:{loan_id}",
    )


def queue_fine_created(db: Session, user, book_title: str, fine_id: int, amount_paise: int):
    return queue(
        db,
        kind="fine_created",
        to_email=user.email,
        subject="A late fine was added to your account",
        body=(
            f'Hello {user.name},\n\n"{book_title}" was returned late. '
            f"A fine of {rupees(amount_paise)} was added. You can pay it at the library desk.\n"
            "\nLibCheck"
        ),
        dedupe_key=f"fine_created:{fine_id}",
    )


def queue_reservation_ready(db: Session, user, book_title: str, reservation_id: int, until):
    return queue(
        db,
        kind="reservation_ready",
        to_email=user.email,
        subject=f"Your reserved book is ready: {book_title}",
        body=(
            f'Hello {user.name},\n\n"{book_title}" is being held for you.\n'
            f"Please collect it at the library desk before {_day(until)}, "
            f"{until:%H:%M} UTC. After that the hold is released.\n\nLibCheck"
        ),
        dedupe_key=f"reservation_ready:{reservation_id}",
    )


# ------------------------------------------------------------------ reminders


def enqueue_reminders(db: Session, settings: Settings, now: datetime | None = None) -> dict:
    """Queue 'due soon' and 'overdue' emails for active loans. Safe to run as often as you
    like: the dedupe key makes a second run add nothing. One transaction."""
    now = now or utcnow()
    soon = now + timedelta(days=settings.reminder_days_before_due)
    due_soon = overdue = 0
    loans = db.scalars(
        select(Loan).where(Loan.returned_at.is_(None), Loan.due_at <= soon).order_by(Loan.id)
    ).all()
    for loan in loans:
        title = loan.copy.book.title
        if loan.due_at < now:
            made = queue(
                db, kind="overdue", to_email=loan.user.email,
                subject=f"Overdue: {title}",
                body=(
                    f"Hello {loan.user.name},\n\n\"{title}\" was due on {_day(loan.due_at)} and is "
                    "now overdue. A fine of Rs 5 per day (up to Rs 500) applies when it is "
                    "returned.\n\nLibCheck"
                ),
                dedupe_key=f"overdue:{loan.id}",
            )  # fmt: skip
            overdue += made is not None
        else:
            # The key includes the due date: after a renewal the new date is a new reminder.
            made = queue(
                db, kind="due_soon", to_email=loan.user.email,
                subject=f"Due soon: {title}",
                body=(
                    f"Hello {loan.user.name},\n\n\"{title}\" is due back on "
                    f"{_day(loan.due_at)}.\n\nLibCheck"
                ),
                dedupe_key=f"due_soon:{loan.id}:{loan.due_at.date().isoformat()}",
            )  # fmt: skip
            due_soon += made is not None
    db.commit()
    return {"due_soon": due_soon, "overdue": overdue}


# -------------------------------------------------------------------- delivery


@dataclass
class DeliveryResult:
    sent: int = 0
    retry_later: int = 0
    gave_up: int = 0


def deliver_pending(
    database: Database,
    settings: Settings,
    sender: Sender,
    now: datetime | None = None,
    batch: int = 50,
) -> DeliveryResult:
    """Send waiting emails. Each result is saved in its own short transaction, and the mail
    server is never contacted while a database write lock is held.

    A failed email stays 'pending' and is tried again on the next run, up to
    `email_max_retries` retries (so 1 + 3 tries in total); then it becomes 'failed'.
    Every status change writes a system audit row. Run ONE worker at a time.
    """
    result = DeliveryResult()
    with database.read_session() as db:
        waiting = [
            (e.id, e.to_email, e.subject, e.body)
            for e in db.scalars(
                select(EmailOutbox)
                .where(EmailOutbox.status == "pending")
                .order_by(EmailOutbox.id)
                .limit(batch)
            )
        ]
    for email_id, to_email, subject, body in waiting:
        error = None
        try:
            sender.send(to_email, subject, body, f"outbox-{email_id}")
        except Exception as exc:  # any sender problem is recorded, never raised
            error = f"{type(exc).__name__}: {exc}"[:500]
        with database.write_session() as db:
            entry = db.get(EmailOutbox, email_id)
            if entry is None or entry.status != "pending":
                continue
            before = {"status": entry.status, "attempts": entry.attempts}
            entry.attempts += 1
            if error is None:
                entry.status, entry.sent_at, entry.last_error = "sent", now or utcnow(), None
                result.sent += 1
                action = "email.sent"
            else:
                entry.last_error = error
                if entry.attempts > settings.email_max_retries:
                    entry.status = "failed"
                    result.gave_up += 1
                    action = "email.failed"
                else:
                    result.retry_later += 1
                    action = "email.attempt_failed"
            audit.record(
                db, actor_id=None, action=action, entity_type="email_outbox", entity_id=email_id,
                before=before, after={"status": entry.status, "attempts": entry.attempts},
            )  # fmt: skip
            db.commit()
    return result
