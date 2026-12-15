import pytest
from sqlalchemy import text
from sqlalchemy.exc import DatabaseError
from sqlalchemy.orm import Session

from app.models.audit import AuditLog
from app.models.user import User
from tests.helpers import TEST_PASSWORD

API = "/api/v1"


def test_admin_reads_audit_log_newest_first_with_filters(
    client, admin, member, headers_for, audit_rows
):
    headers = headers_for(admin)
    client.patch(f"{API}/users/{member.id}/role", json={"role": "librarian"}, headers=headers)
    client.patch(f"{API}/users/{member.id}/active", json={"is_active": False}, headers=headers)
    body = client.get(f"{API}/audit-logs", headers=headers).json()
    assert [e["action"] for e in body["items"]] == ["user.disabled", "user.role_changed"]
    only = client.get(f"{API}/audit-logs?action=user.role_changed", headers=headers).json()
    assert only["total"] == 1
    assert only["items"][0]["actor_id"] == admin.id
    by_entity = client.get(
        f"{API}/audit-logs?entity_type=user&entity_id={member.id}", headers=headers
    ).json()
    assert by_entity["total"] == 2


@pytest.mark.parametrize("method", ["post", "put", "patch", "delete"])
def test_api_has_no_way_to_write_audit_rows(client, admin, headers_for, method):
    headers = headers_for(admin)
    for path in (f"{API}/audit-logs", f"{API}/audit-logs/1"):
        response = getattr(client, method)(path, headers=headers)
        assert response.status_code in (404, 405)


def test_database_itself_refuses_to_change_or_delete_audit_rows(
    app, client, admin, member, headers_for
):
    client.patch(
        f"{API}/users/{member.id}/role", json={"role": "librarian"}, headers=headers_for(admin)
    )
    with app.state.db.write_session() as db:
        with pytest.raises(DatabaseError, match="cannot be changed"):
            db.execute(text("UPDATE audit_logs SET action = 'tampered'"))
        db.rollback()
        with pytest.raises(DatabaseError, match="cannot be deleted"):
            db.execute(text("DELETE FROM audit_logs"))
        db.rollback()


def test_no_password_or_token_ever_lands_in_the_audit_table(
    client, app, create_user, headers_for, audit_rows
):
    client.post(
        f"{API}/auth/register",
        json={"email": "secret.check@example.com", "name": "S", "password": "my-unique-secret-pw"},
    )
    person = create_user("member")
    client.post(f"{API}/auth/login", json={"email": person.email, "password": "wrong"})
    token = client.post(
        f"{API}/auth/login", json={"email": person.email, "password": TEST_PASSWORD}
    ).json()["access_token"]
    admin = create_user("admin")
    client.patch(f"{API}/users/{person.id}", json={"name": "Changed"}, headers=headers_for(admin))
    dump = " ".join(f"{r.before} {r.after}" for r in audit_rows())
    assert audit_rows()  # there is something to check
    for secret in ("my-unique-secret-pw", TEST_PASSWORD, "argon2", token, "password_hash"):
        assert secret not in dump


def test_audit_row_is_rolled_back_together_with_the_change(
    client, admin, member, headers_for, db_rows, audit_rows, monkeypatch
):
    """Force an error AFTER the audit row was added but BEFORE the commit succeeds."""

    def explode(self):
        raise RuntimeError("disk on fire")

    headers = headers_for(admin)  # build headers first (it uses sessions)
    monkeypatch.setattr(Session, "commit", explode)
    safe_client = type(client)(client.app, raise_server_exceptions=False)
    response = safe_client.patch(
        f"{API}/users/{member.id}/role", json={"role": "librarian"}, headers=headers
    )
    monkeypatch.undo()

    assert response.status_code == 500
    assert response.json()["error"]["code"] == "internal_error"
    assert audit_rows() == []  # the audit row did not survive
    assert (
        next(u for u in db_rows(User) if u.id == member.id).role == "member"
    )  # nor did the change


def test_every_audit_row_has_a_timestamp(client, admin, member, headers_for, db_rows):
    client.patch(
        f"{API}/users/{member.id}/role", json={"role": "librarian"}, headers=headers_for(admin)
    )
    [row] = db_rows(AuditLog)
    assert row.created_at.tzinfo is not None
