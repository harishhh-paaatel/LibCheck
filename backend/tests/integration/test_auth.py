from datetime import timedelta

import pytest
from sqlalchemy import text

from app.models.base import utcnow
from app.models.user import User
from app.security import create_access_token
from app.services.auth import INVALID_CREDENTIALS_MESSAGE
from tests.helpers import TEST_PASSWORD

API = "/api/v1"


def register(client, **overrides):
    body = {"email": "new.reader@example.com", "name": "New Reader", "password": "a-good-password"}
    body.update(overrides)
    return client.post(f"{API}/auth/register", json=body)


def login(client, email, password=TEST_PASSWORD):
    return client.post(f"{API}/auth/login", json={"email": email, "password": password})


# ---------------------------------------------------------------- register


def test_register_creates_a_member(client, db_rows):
    response = register(client)
    assert response.status_code == 201
    body = response.json()
    assert body["role"] == "member"
    assert body["email"] == "new.reader@example.com"
    assert "password" not in body and "password_hash" not in body
    assert [u.email for u in db_rows(User)] == ["new.reader@example.com"]


def test_register_cannot_choose_a_role(client, db_rows):
    response = register(client, role="admin")
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"
    assert db_rows(User) == []


def test_register_stores_an_argon2_hash_not_the_password(client, db_rows):
    register(client, password="a-good-password")
    stored = db_rows(User)[0].password_hash
    assert stored.startswith("$argon2")
    assert "a-good-password" not in stored


def test_register_normalises_email_case(client):
    assert (
        register(client, email="Mixed.Case@Example.com").json()["email"] == "mixed.case@example.com"
    )


def test_register_duplicate_email_is_409_even_with_different_case(client):
    assert register(client).status_code == 201
    response = register(client, email="NEW.reader@example.com")
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "email_taken"


@pytest.mark.parametrize(
    "overrides",
    [
        {"password": "short"},
        {"password": "x" * 129},
        {"email": "not-an-email"},
        {"name": "   "},
        {"name": ""},
    ],
)
def test_register_rejects_bad_input(client, overrides):
    assert register(client, **overrides).status_code == 422


def test_validation_error_does_not_echo_the_password(client):
    response = register(client, password="short")
    assert "short" not in response.text
    assert "input" not in str(response.json())


def test_register_writes_an_audit_row_without_secrets(client, audit_rows):
    register(client, password="a-good-password")
    [row] = audit_rows("user.registered")
    assert row.entity_type == "user"
    assert row.before is None
    assert row.after["email"] == "new.reader@example.com"
    assert row.actor_id == row.entity_id  # the new user is the actor
    assert "password" not in str(row.after) and "argon2" not in str(row.after)


# ------------------------------------------------------------------- login


def test_login_returns_a_working_token(client, member):
    response = login(client, member.email)
    assert response.status_code == 200
    body = response.json()
    assert body["token_type"] == "bearer"
    assert body["expires_in"] == 30 * 60
    me = client.get(f"{API}/auth/me", headers={"Authorization": f"Bearer {body['access_token']}"})
    assert me.status_code == 200
    assert me.json()["email"] == member.email


def test_login_is_case_insensitive_on_email(client, member):
    assert login(client, member.email.upper()).status_code == 200


def test_wrong_email_and_wrong_password_give_identical_responses(client, member):
    unknown_email = login(client, "nobody@example.com")
    wrong_password = login(client, member.email, "wrong-password")
    assert unknown_email.status_code == wrong_password.status_code == 401
    assert unknown_email.json() == wrong_password.json()
    assert unknown_email.json()["error"]["message"] == INVALID_CREDENTIALS_MESSAGE
    assert unknown_email.json()["error"]["code"] == "invalid_credentials"


def test_failed_login_count_is_saved_even_though_the_request_returns_401(
    client, member, db_rows, audit_rows
):
    assert login(client, member.email, "wrong").status_code == 401
    assert login(client, member.email, "wrong").status_code == 401
    [user] = db_rows(User)
    assert user.failed_login_count == 2  # the 401 did not roll the counter back
    assert len(audit_rows("auth.login_failed")) == 2


def test_account_locks_after_5_failures_and_locked_response_matches_wrong_password(
    client, member, db_rows
):
    responses = [login(client, member.email, "wrong") for _ in range(5)]
    assert all(r.status_code == 401 for r in responses)
    [user] = db_rows(User)
    assert user.failed_login_count == 5
    assert user.locked_until is not None and user.locked_until > utcnow()

    # Even the CORRECT password is refused while locked, with the same body.
    locked = login(client, member.email, TEST_PASSWORD)
    assert locked.status_code == 401
    assert locked.json() == responses[0].json()
    assert locked.json()["error"]["message"] == INVALID_CREDENTIALS_MESSAGE


def test_locked_account_does_not_keep_counting(client, member, db_rows):
    for _ in range(5):
        login(client, member.email, "wrong")
    login(client, member.email, "wrong")  # while locked
    assert db_rows(User)[0].failed_login_count == 5


def test_lock_expires_and_success_resets_the_counter(app, client, member, db_rows, audit_rows):
    for _ in range(5):
        login(client, member.email, "wrong")
    with app.state.db.write_session() as db:  # pretend 16 minutes passed
        db.execute(
            text("UPDATE users SET locked_until = :t"),
            {"t": (utcnow() - timedelta(minutes=1)).strftime("%Y-%m-%d %H:%M:%S")},
        )
        db.commit()
    assert login(client, member.email).status_code == 200
    user = db_rows(User)[0]
    assert user.failed_login_count == 0 and user.locked_until is None
    assert len(audit_rows("auth.login_counter_reset")) == 1


def test_success_before_lockout_resets_counter(client, member, db_rows):
    login(client, member.email, "wrong")
    login(client, member.email, "wrong")
    assert login(client, member.email).status_code == 200
    assert db_rows(User)[0].failed_login_count == 0


def test_failure_after_expired_lock_locks_again(app, client, member, db_rows):
    for _ in range(5):
        login(client, member.email, "wrong")
    with app.state.db.write_session() as db:
        db.execute(
            text("UPDATE users SET locked_until = :t"),
            {"t": (utcnow() - timedelta(minutes=1)).strftime("%Y-%m-%d %H:%M:%S")},
        )
        db.commit()
    login(client, member.email, "wrong")
    assert db_rows(User)[0].locked_until > utcnow()


def test_disabled_user_cannot_log_in_and_gets_the_same_message(client, create_user):
    disabled = create_user("member", is_active=False)
    response = login(client, disabled.email)
    assert response.status_code == 401
    assert response.json()["error"]["message"] == INVALID_CREDENTIALS_MESSAGE


def test_login_does_not_write_audit_when_nothing_changed(client, member, audit_rows):
    login(client, member.email)
    login(client, "ghost@example.com", "x")
    assert audit_rows() == []


# ------------------------------------------------------------ token checks


def test_no_token_is_401_in_standard_format(client):
    response = client.get(f"{API}/auth/me")
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "not_authenticated"
    assert response.headers["www-authenticate"] == "Bearer"


def test_garbage_token_is_401(client):
    response = client.get(f"{API}/auth/me", headers={"Authorization": "Bearer nonsense"})
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "invalid_token"


def test_expired_token_is_401(app, client, settings, member):
    with app.state.db.read_session() as db:
        user = db.get(User, member.id)
        token = create_access_token(user, settings, now=utcnow() - timedelta(minutes=31))
    response = client.get(f"{API}/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "token_expired"


def test_disabled_user_loses_access_immediately(client, admin, member, headers_for):
    member_headers = headers_for(member)
    assert client.get(f"{API}/auth/me", headers=member_headers).status_code == 200
    disable = client.patch(
        f"{API}/users/{member.id}/active", json={"is_active": False}, headers=headers_for(admin)
    )
    assert disable.status_code == 200
    old = client.get(f"{API}/auth/me", headers=member_headers)
    assert old.status_code == 401
    assert old.json()["error"]["code"] == "session_revoked"


def test_role_change_makes_old_tokens_stop_working(client, admin, member, headers_for):
    old_headers = headers_for(member)
    client.patch(
        f"{API}/users/{member.id}/role", json={"role": "librarian"}, headers=headers_for(admin)
    )
    assert client.get(f"{API}/auth/me", headers=old_headers).status_code == 401
    fresh = login(client, member.email).json()
    me = client.get(
        f"{API}/auth/me", headers={"Authorization": f"Bearer {fresh['access_token']}"}
    ).json()
    assert me["role"] == "librarian"


def test_permissions_use_the_database_role_not_a_claim(client, admin, member, headers_for):
    """A librarian-only route is refused for a member even with a perfectly valid token."""
    response = client.get(f"{API}/members?q=ab", headers=headers_for(member))
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "forbidden"
