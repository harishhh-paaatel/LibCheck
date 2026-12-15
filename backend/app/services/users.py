"""User management: business rules and transactions. No HTTP in here."""

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.errors import Conflict, NotFound
from app.models.user import User
from app.security import hash_password
from app.services import audit
from app.services.common import like_pattern, paginate


def snapshot(user: User) -> dict:
    """The audit view of a user. password_hash is NOT included, on purpose."""
    return {
        "id": user.id,
        "email": user.email,
        "name": user.name,
        "role": user.role,
        "is_active": user.is_active,
        "token_version": user.token_version,
        "failed_login_count": user.failed_login_count,
        "locked_until": user.locked_until.isoformat() if user.locked_until else None,
    }


def get_user(db: Session, user_id: int) -> User:
    user = db.get(User, user_id)
    if user is None:
        raise NotFound("User not found.", "user_not_found")
    return user


def list_users(
    db: Session,
    page: int,
    page_size: int,
    role: str | None = None,
    is_active: bool | None = None,
    q: str | None = None,
) -> tuple[list[User], int]:
    query = select(User).order_by(User.id)
    if role:
        query = query.where(User.role == role)
    if is_active is not None:
        query = query.where(User.is_active == is_active)
    if q:
        pattern = like_pattern(q)
        query = query.where(
            or_(User.name.like(pattern, escape="\\"), User.email.like(pattern, escape="\\"))
        )
    return paginate(db, query, page, page_size)


def search_members(db: Session, q: str, page: int, page_size: int) -> tuple[list[User], int]:
    """Desk lookup for librarians: active MEMBERS matching name or email."""
    pattern = like_pattern(q)
    query = (
        select(User)
        .where(User.role == "member", User.is_active.is_(True))
        .where(or_(User.name.like(pattern, escape="\\"), User.email.like(pattern, escape="\\")))
        .order_by(User.name, User.id)
    )
    return paginate(db, query, page, page_size)


def update_profile(
    db: Session, actor: User, user_id: int, name: str | None, email: str | None
) -> User:
    user = get_user(db, user_id)
    before = snapshot(user)
    if email is not None and email != user.email:
        if db.scalar(select(User.id).where(User.email == email)) is not None:
            raise Conflict("Another account already uses this email.", "email_taken")
        user.email = email
    if name is not None:
        user.name = name
    after = snapshot(user)
    if after != before:
        audit.record(
            db,
            actor_id=actor.id,
            action="user.updated",
            entity_type="user",
            entity_id=user.id,
            before=before,
            after=after,
        )
    db.commit()
    return user


def set_role(db: Session, actor: User, user_id: int, role: str) -> User:
    if actor.id == user_id:
        # An admin cannot demote themselves, so at least one admin always remains.
        raise Conflict("You cannot change your own role.", "cannot_modify_self")
    user = get_user(db, user_id)
    if user.role != role:
        before = snapshot(user)
        user.role = role
        user.token_version += 1  # old tokens stop working immediately
        audit.record(
            db,
            actor_id=actor.id,
            action="user.role_changed",
            entity_type="user",
            entity_id=user.id,
            before=before,
            after=snapshot(user),
        )
    db.commit()
    return user


def set_active(db: Session, actor: User, user_id: int, is_active: bool) -> User:
    if actor.id == user_id:
        raise Conflict("You cannot disable your own account.", "cannot_modify_self")
    user = get_user(db, user_id)
    if user.is_active != is_active:
        before = snapshot(user)
        user.is_active = is_active
        user.token_version += 1
        audit.record(
            db,
            actor_id=actor.id,
            action="user.enabled" if is_active else "user.disabled",
            entity_type="user",
            entity_id=user.id,
            before=before,
            after=snapshot(user),
        )
    db.commit()
    return user


def create_admin(db: Session, email: str, name: str, password: str) -> User:
    """Used ONLY by the command-line script. There is no API route for this."""
    password_hash = hash_password(password)  # slow work before the write lock is taken
    if db.scalar(select(User.id).where(User.email == email)) is not None:
        raise Conflict("An account with this email already exists.", "email_taken")
    user = User(email=email, name=name, password_hash=password_hash, role="admin")
    db.add(user)
    db.flush()  # assigns user.id
    audit.record(
        db,
        actor_id=None,  # the system, not a logged-in person
        action="user.admin_created",
        entity_type="user",
        entity_id=user.id,
        after=snapshot(user),
    )
    db.commit()
    return user
