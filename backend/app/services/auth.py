"""Registration and login rules."""

from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.errors import Conflict, Unauthorized
from app.models.base import utcnow
from app.models.user import User
from app.security import hash_password, verify_dummy, verify_password
from app.services import audit
from app.services.users import snapshot
from app.settings import Settings

# ONE message for every login failure: unknown email, wrong password, locked account,
# disabled account. The caller can never tell which one it was.
INVALID_CREDENTIALS_MESSAGE = "Invalid email or password."


class InvalidCredentials(Unauthorized):
    default_code = "invalid_credentials"

    def __init__(self):
        super().__init__(INVALID_CREDENTIALS_MESSAGE)


def register_member(db: Session, email: str, name: str, password: str) -> User:
    """Public registration. The role is ALWAYS member; the caller cannot choose it."""
    password_hash = hash_password(password)  # slow, so do it before the write lock is used
    if db.scalar(select(User.id).where(User.email == email)) is not None:
        raise Conflict("An account with this email already exists.", "email_taken")
    user = User(email=email, name=name, password_hash=password_hash, role="member")
    db.add(user)
    db.flush()  # assigns user.id
    audit.record(
        db,
        actor_id=user.id,
        action="user.registered",
        entity_type="user",
        entity_id=user.id,
        after=snapshot(user),
    )
    db.commit()
    return user


def login(
    db: Session, settings: Settings, email: str, password: str, now: datetime | None = None
) -> User:
    now = now or utcnow()
    user = db.scalar(select(User).where(User.email == email))
    if user is None:
        verify_dummy(password)  # same amount of work as a real check
        raise InvalidCredentials()

    password_ok = verify_password(user.password_hash, password)  # always checked
    is_locked = user.locked_until is not None and user.locked_until > now
    if is_locked or not user.is_active:
        # Nothing changes, so nothing to save. Same message as a wrong password.
        raise InvalidCredentials()

    if not password_ok:
        before = snapshot(user)
        user.failed_login_count += 1
        if user.failed_login_count >= settings.max_failed_logins:
            user.locked_until = now + timedelta(minutes=settings.lockout_minutes)
        audit.record(
            db,
            actor_id=None,
            action="auth.login_failed",
            entity_type="user",
            entity_id=user.id,
            before=before,
            after=snapshot(user),
        )
        # COMMIT FIRST, then raise. If we raised without committing, the request's
        # rollback would undo the counter and the lockout would never trigger.
        db.commit()
        raise InvalidCredentials()

    if user.failed_login_count or user.locked_until:
        before = snapshot(user)
        user.failed_login_count = 0
        user.locked_until = None
        audit.record(
            db,
            actor_id=user.id,
            action="auth.login_counter_reset",
            entity_type="user",
            entity_id=user.id,
            before=before,
            after=snapshot(user),
        )
        db.commit()
    return user
