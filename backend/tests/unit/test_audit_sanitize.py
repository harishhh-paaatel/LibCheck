from app.services.audit import REDACTED, sanitize


def test_password_like_and_token_like_keys_are_redacted():
    clean = sanitize(
        {
            "password": "hunter2",
            "password_hash": "$argon2...",
            "new_password": "x",
            "access_token": "abc",
            "Token": "abc",
            "name": "Asha",
        }
    )
    assert clean["name"] == "Asha"
    for key in ("password", "password_hash", "new_password", "access_token", "Token"):
        assert clean[key] == REDACTED


def test_token_version_is_not_treated_as_a_secret():
    assert sanitize({"token_version": 4}) == {"token_version": 4}


def test_none_stays_none():
    assert sanitize(None) is None
