TEST_PASSWORD = "correct-horse-battery"


def set_loan_times(app, loan_id, *, due_in_days=None, borrowed_days_ago=None):
    """Move a loan's dates directly in the database (tests can't wait 14 days)."""
    from datetime import timedelta

    from sqlalchemy import text

    from app.models.base import utcnow

    def stamp(delta):
        return (utcnow() + delta).replace(tzinfo=None).strftime("%Y-%m-%d %H:%M:%S.%f")

    with app.state.db.write_session() as db:
        if borrowed_days_ago is not None:
            db.execute(
                text("UPDATE loans SET borrowed_at = :t WHERE id = :i"),
                {"t": stamp(timedelta(days=-borrowed_days_ago)), "i": loan_id},
            )
        if due_in_days is not None:
            db.execute(
                text("UPDATE loans SET due_at = :t WHERE id = :i"),
                {"t": stamp(timedelta(days=due_in_days)), "i": loan_id},
            )
        db.commit()
