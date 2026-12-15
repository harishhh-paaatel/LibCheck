from datetime import timedelta
from types import SimpleNamespace

import jwt
import pytest

from app.errors import Unauthorized
from app.models.base import utcnow
from app.security import create_access_token, decode_access_token, hash_password, verify_password
from app.settings import Settings

USER = SimpleNamespace(id=7, token_version=3)


@pytest.fixture
def settings() -> Settings:
    return Settings(_env_file=None, env="test", jwt_secret="unit-test-secret-unit-test-secret-1")


def test_password_is_hashed_with_argon2_and_verifies():
    hashed = hash_password("my-password-1")
    assert hashed.startswith("$argon2")
    assert "my-password-1" not in hashed
    assert verify_password(hashed, "my-password-1")
    assert not verify_password(hashed, "wrong")


def test_same_password_gets_different_hashes():
    assert hash_password("same-password") != hash_password("same-password")


def test_verify_against_garbage_hash_is_false_not_an_error():
    assert verify_password("not-a-hash", "x") is False


def test_token_round_trip(settings):
    token = create_access_token(USER, settings)
    assert decode_access_token(token, settings) == (7, 3)


def test_token_expires_after_30_minutes(settings):
    token = create_access_token(USER, settings)
    claims = jwt.decode(token, settings.jwt_secret, algorithms=["HS256"])
    assert claims["exp"] - claims["iat"] == 30 * 60


def test_expired_token_is_rejected(settings):
    old = utcnow() - timedelta(minutes=31)
    token = create_access_token(USER, settings, now=old)
    with pytest.raises(Unauthorized) as error:
        decode_access_token(token, settings)
    assert error.value.code == "token_expired"


def test_token_just_inside_30_minutes_still_works(settings):
    recent = utcnow() - timedelta(minutes=29)
    assert decode_access_token(create_access_token(USER, settings, now=recent), settings)


def test_tampered_token_is_rejected(settings):
    token = create_access_token(USER, settings)
    with pytest.raises(Unauthorized) as error:
        decode_access_token(token[:-3] + "abc", settings)
    assert error.value.code == "invalid_token"


def test_token_signed_with_another_secret_is_rejected(settings):
    other = Settings(_env_file=None, env="test", jwt_secret="a-completely-different-secret-value-1")
    with pytest.raises(Unauthorized):
        decode_access_token(create_access_token(USER, other), settings)


def test_unsigned_alg_none_token_is_rejected(settings):
    claims = {"sub": "7", "tv": 3, "exp": utcnow() + timedelta(minutes=5)}
    forged = jwt.encode(claims, key=None, algorithm="none")
    with pytest.raises(Unauthorized):
        decode_access_token(forged, settings)


def test_token_without_required_claims_is_rejected(settings):
    forged = jwt.encode({"sub": "7"}, settings.jwt_secret, algorithm="HS256")
    with pytest.raises(Unauthorized):
        decode_access_token(forged, settings)


def test_garbage_is_rejected(settings):
    with pytest.raises(Unauthorized):
        decode_access_token("not.a.jwt", settings)


def test_token_does_not_contain_the_role(settings):
    token = create_access_token(USER, settings)
    assert "role" not in jwt.decode(token, settings.jwt_secret, algorithms=["HS256"])
