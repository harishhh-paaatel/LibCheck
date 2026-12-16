"""Email outbox: queued inside the action's transaction, sent by the worker."""

from datetime import timedelta
from email import message_from_bytes

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.cli import email_worker
from app.models.base import utcnow
from app.models.email import EmailOutbox
from app.models.fine import Fine
from app.models.loan import Loan
from app.services import email as email_service
from app.services import mailer
from app.settings import get_settings
from tests.factories import expire_hold, make_fine, make_loan, make_reservation, seed_catalogue
from tests.helpers import set_loan_times

API = "/api/v1"


@pytest.fixture
def seeded(app, admin):
    return seed_catalogue(app, admin)


@pytest.fixture
def desk(librarian, headers_for):
    return headers_for(librarian)


class Recorder:
    """A sender that remembers what it was asked to send, and can be told to fail."""

    def __init__(self, failures=0):
        self.failures = failures
        self.calls = 0
        self.delivered = []

    def send(self, to_email, subject, body, message_id):
        self.calls += 1
        if self.calls <= self.failures:
            raise ConnectionRefusedError("mail server is down")
        self.delivered.append((to_email, subject, body))


def kinds(db_rows):
    return [e.kind for e in db_rows(EmailOutbox)]


def deliver(app, sender):
    return email_service.deliver_pending(app.state.db, app.state.settings, sender)


def reminders(app, **kwargs):
    with app.state.db.write_session() as db:
        return email_service.enqueue_reminders(db, app.state.settings, **kwargs)


# ------------------------------------------------- queued by the actions


def test_issuing_a_loan_queues_one_email_and_sends_nothing_yet(
    client, desk, member, seeded, db_rows, audit_rows
):
    response = client.post(
        f"{API}/loans", json={"user_id": member.id, "barcode": seeded.barcode}, headers=desk
    )
    assert response.status_code == 201
    [mail] = db_rows(EmailOutbox)
    assert (mail.kind, mail.to_email, mail.status) == ("loan_issued", member.email, "pending")
    assert mail.attempts == 0 and "Seed Book" in mail.subject
    [queued] = audit_rows("email.queued")
    assert queued.actor_id is None


def test_late_return_queues_a_fine_email(app, admin, member, seeded, db_rows):
    make_fine(app, admin, member, seeded.book_id, days_late=3)
    assert kinds(db_rows) == ["loan_issued", "fine_created"]
    assert "Rs 15.00" in db_rows(EmailOutbox)[1].body


def test_return_with_a_queue_emails_the_next_person(
    client, desk, app, admin, member, create_user, seeded, db_rows
):
    loan_id = make_loan(app, admin, member, seeded.barcode)
    waiting = create_user("member")
    make_reservation(app, waiting, seeded.book_id)
    client.post(f"{API}/loans/{loan_id}/return", headers=desk)
    ready = [e for e in db_rows(EmailOutbox) if e.kind == "reservation_ready"]
    assert [e.to_email for e in ready] == [waiting.email]


def test_a_return_that_fails_leaves_no_email_behind(
    app, client, desk, member, seeded, db_rows, monkeypatch
):
    from starlette.testclient import TestClient

    from app.services import audit

    loan_id = make_loan(app, member, member, seeded.barcode)
    set_loan_times(app, loan_id, due_in_days=-5, borrowed_days_ago=19)
    real = audit.record

    def failing(db, **kwargs):
        if kwargs["action"] == "loan.returned":
            raise RuntimeError("crash mid-return")
        return real(db, **kwargs)

    monkeypatch.setattr(audit, "record", failing)
    response = TestClient(app, raise_server_exceptions=False).post(
        f"{API}/loans/{loan_id}/return", headers=desk
    )
    monkeypatch.undo()
    assert response.status_code == 500
    assert db_rows(Fine) == []
    assert kinds(db_rows) == ["loan_issued"]  # the queued fine email was rolled back too


def test_a_bug_while_queueing_an_email_does_not_break_the_return(
    app, client, desk, member, seeded, db_rows, monkeypatch
):
    loan_id = make_loan(app, member, member, seeded.barcode)
    set_loan_times(app, loan_id, due_in_days=-5, borrowed_days_ago=19)

    def broken(*args, **kwargs):
        raise RuntimeError("email code is broken")

    monkeypatch.setattr(email_service, "EmailOutbox", broken)
    response = client.post(f"{API}/loans/{loan_id}/return", headers=desk)
    monkeypatch.undo()
    assert response.status_code == 200
    assert len(db_rows(Fine)) == 1  # the return and its fine are saved
    assert kinds(db_rows) == ["loan_issued"]  # only the notification was lost


def test_a_dead_mail_server_does_not_affect_loans_or_returns(
    client, desk, app, member, seeded, db_rows
):
    loan = client.post(
        f"{API}/loans", json={"user_id": member.id, "barcode": seeded.barcode}, headers=desk
    )
    assert deliver(app, Recorder(failures=999)).retry_later == 1
    assert client.post(f"{API}/loans/{loan.json()['id']}/return", headers=desk).status_code == 200
    assert db_rows(Loan)[0].returned_at is not None


# ------------------------------------------------------------- reminders


def test_due_soon_reminder_is_queued_once(app, admin, member, seeded, db_rows):
    loan_id = make_loan(app, admin, member, seeded.barcode)
    set_loan_times(app, loan_id, due_in_days=1)
    assert reminders(app) == {"due_soon": 1, "overdue": 0}
    assert reminders(app) == {"due_soon": 0, "overdue": 0}  # never twice
    assert kinds(db_rows).count("due_soon") == 1


def test_no_reminder_for_a_loan_due_later_or_already_returned(
    client, desk, app, admin, member, seeded, db_rows
):
    loan_id = make_loan(app, admin, member, seeded.barcode)
    assert reminders(app) == {"due_soon": 0, "overdue": 0}  # due in 14 days
    set_loan_times(app, loan_id, due_in_days=1)
    client.post(f"{API}/loans/{loan_id}/return", headers=desk)
    assert reminders(app) == {"due_soon": 0, "overdue": 0}


def test_overdue_reminder_is_queued_once_even_days_later(app, admin, member, seeded, db_rows):
    loan_id = make_loan(app, admin, member, seeded.barcode)
    set_loan_times(app, loan_id, due_in_days=-1, borrowed_days_ago=15)
    assert reminders(app) == {"due_soon": 0, "overdue": 1}
    assert reminders(app, now=utcnow() + timedelta(days=10)) == {"due_soon": 0, "overdue": 0}


def test_renewed_loan_gets_a_reminder_for_its_new_due_date(app, admin, member, seeded, db_rows):
    loan_id = make_loan(app, admin, member, seeded.barcode)
    set_loan_times(app, loan_id, due_in_days=1)
    reminders(app)
    set_loan_times(app, loan_id, due_in_days=15)  # renewed
    assert reminders(app, now=utcnow() + timedelta(days=14)) == {"due_soon": 1, "overdue": 0}


# -------------------------------------------------------------- delivery


def queue_one(app, key="k1"):
    with app.state.db.write_session() as db:
        email_service.queue(
            db, kind="loan_issued", to_email="reader@example.com", subject="S", body="B",
            dedupe_key=key,
        )  # fmt: skip
        db.commit()


def test_delivery_sends_once_and_audits_as_system(app, db_rows, audit_rows):
    queue_one(app)
    sender = Recorder()
    assert deliver(app, sender).sent == 1
    assert deliver(app, sender).sent == 0  # not sent again
    assert len(sender.delivered) == 1
    [mail] = db_rows(EmailOutbox)
    assert mail.status == "sent" and mail.sent_at is not None and mail.attempts == 1
    [row] = audit_rows("email.sent")
    assert row.actor_id is None


def test_failed_email_is_retried_three_times_then_given_up(app, db_rows, audit_rows):
    queue_one(app)
    sender = Recorder(failures=999)
    results = [deliver(app, sender) for _ in range(6)]
    assert sender.calls == 4  # first try + 3 retries, then never again
    assert [r.retry_later for r in results[:4]] == [1, 1, 1, 0]
    assert results[3].gave_up == 1
    [mail] = db_rows(EmailOutbox)
    assert mail.status == "failed" and mail.attempts == 4
    assert "ConnectionRefusedError" in mail.last_error
    assert len(audit_rows("email.attempt_failed")) == 3 and len(audit_rows("email.failed")) == 1


def test_a_retry_that_works_clears_the_error(app, db_rows):
    queue_one(app)
    sender = Recorder(failures=2)
    for _ in range(3):
        deliver(app, sender)
    [mail] = db_rows(EmailOutbox)
    assert (mail.status, mail.attempts, mail.last_error) == ("sent", 3, None)


def test_the_same_dedupe_key_is_only_queued_once(app, db_rows):
    queue_one(app, "same")
    queue_one(app, "same")
    assert len(db_rows(EmailOutbox)) == 1


def test_database_enforces_unique_key_and_valid_status(app):
    queue_one(app, "dup")
    with app.state.db.write_session() as db:
        with pytest.raises(IntegrityError, match="UNIQUE"):
            db.execute(
                text(
                    "INSERT INTO email_outbox (to_email, kind, subject, body, dedupe_key, "
                    "created_at) VALUES ('a', 'overdue', 's', 'b', 'dup', '2026-01-01')"
                )
            )
        db.rollback()
        with pytest.raises(IntegrityError, match="status_valid"):
            db.execute(text("UPDATE email_outbox SET status = 'lost'"))
        db.rollback()


# ------------------------------------------------------------ the senders


def test_file_sender_writes_a_readable_eml_file(tmp_path, settings):
    configured = settings.model_copy(update={"email_dir": str(tmp_path / "mail")})
    mailer.make_sender(configured).send("reader@example.com", "Hi", "Body text", "outbox-7")
    raw = (tmp_path / "mail" / "outbox-7.eml").read_bytes()
    message = message_from_bytes(raw)
    assert message["To"] == "reader@example.com" and message["Subject"] == "Hi"
    assert "Body text" in message.get_payload()


def test_smtp_sender_talks_to_the_configured_server(monkeypatch, settings):
    """No real server here: a fake stands in for smtplib.SMTP (Mailpit is used in Compose)."""
    seen = {}

    class FakeSmtp:
        def __init__(self, host, port, timeout):
            seen["server"] = (host, port)

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def send_message(self, message):
            seen["to"] = message["To"]

    monkeypatch.setattr(mailer.smtplib, "SMTP", FakeSmtp)
    configured = settings.model_copy(
        update={"email_backend": "smtp", "smtp_host": "mailpit", "smtp_port": 1025}
    )
    mailer.make_sender(configured).send("reader@example.com", "Hi", "Body", "outbox-1")
    assert seen == {"server": ("mailpit", 1025), "to": "reader@example.com"}


# ------------------------------------------------------------- the worker


def test_one_worker_pass_expires_holds_queues_reminders_and_sends(
    app, client, desk, admin, member, create_user, seeded, db_rows
):
    loan_id = make_loan(app, admin, member, seeded.barcode)
    first, second = create_user("member"), create_user("member")
    first_reservation = make_reservation(app, first, seeded.book_id)
    make_reservation(app, second, seeded.book_id)
    client.post(f"{API}/loans/{loan_id}/return", headers=desk)
    expire_hold(app, first_reservation)

    sender = Recorder()
    summary = email_worker.run_once(app.state.settings, app.state.db, sender)

    assert summary["holds_expired"] == 1
    assert summary["emails_sent"] == len(db_rows(EmailOutbox))
    ready_to = [to for to, subject, _ in sender.delivered if "ready" in subject]
    assert ready_to == [first.email, second.email]


def test_worker_command_line_once(app, settings, monkeypatch, tmp_path, db_rows):
    queue_one(app)
    monkeypatch.setenv("LIBCHECK_DATABASE_URL", settings.database_url)
    monkeypatch.setenv("LIBCHECK_EMAIL_DIR", str(tmp_path / "out"))
    get_settings.cache_clear()
    try:
        assert email_worker.main(["--once"]) == 0
    finally:
        get_settings.cache_clear()
    assert [p.name for p in (tmp_path / "out").iterdir()] == ["outbox-1.eml"]
    assert db_rows(EmailOutbox)[0].status == "sent"
