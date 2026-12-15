"""Password hashing (Argon2) and JWT access tokens. No database access here."""

from datetime import datetime, timedelta

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError

from app.errors import Unauthorized
from app.models.base import utcnow
from app.models.user import User
from app.settings import Settings

_hasher = PasswordHasher()  # Argon2id with the library's recommended defaults


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerifyMismatchError, InvalidHashError):
        return False


# Verified against when the email does not exist, so "unknown email" takes about as
# long as "wrong password" and the response time does not reveal which emails exist.
_DUMMY_HASH = _hasher.hash("dummy-password-for-timing")


def verify_dummy(password: str) -> None:
    verify_password(_DUMMY_HASH, password)


def create_access_token(user: User, settings: Settings, now: datetime | None = None) -> str:
    """Token claims: sub = user id, tv = token_version, iat, exp.

    The role is deliberately NOT in the token. It is read from the database on every
    request, so a role change takes effect immediately.
    """
    now = now or utcnow()
    claims = {
        "sub": str(user.id),
        "tv": user.token_version,
        "iat": now,
        "exp": now + timedelta(minutes=settings.access_token_minutes),
    }
    return jwt.encode(claims, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def decode_access_token(token: str, settings: Settings) -> tuple[int, int]:
    """Return (user_id, token_version) or raise Unauthorized."""
    try:
        claims = jwt.decode(
            token,
            settings.jwt_secret,
            algorithms=[settings.jwt_algorithm],  # fixed list: blocks the "alg: none" trick
            options={"require": ["exp", "sub", "tv"]},
        )
        return int(claims["sub"]), int(claims["tv"])
    except jwt.ExpiredSignatureError as exc:
        raise Unauthorized(
            "Your session has expired. Please log in again.", "token_expired"
        ) from exc
    except (jwt.InvalidTokenError, ValueError, TypeError) as exc:
        raise Unauthorized("The access token is not valid.", "invalid_token") from exc
