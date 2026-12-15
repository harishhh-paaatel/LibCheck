import pytest

from app.cli.create_admin import create_admin, main
from app.errors import Conflict
from app.models.user import User
from app.security import verify_password

API = "/api/v1"


def test_script_creates_an_admin_who_can_log_in(app, client, settings, db_rows, audit_rows):
    user = create_admin(settings, "Boss@Example.com", "Boss Person", "admin-password-1")
    assert user.role == "admin"
    [stored] = db_rows(User)
    assert stored.email == "boss@example.com"
    assert verify_password(stored.password_hash, "admin-password-1")
    login = client.post(
        f"{API}/auth/login", json={"email": "boss@example.com", "password": "admin-password-1"}
    )
    assert login.status_code == 200 and login.json()["user"]["role"] == "admin"
    [row] = audit_rows("user.admin_created")
    assert row.actor_id is None and "admin-password-1" not in str(row.after)


def test_duplicate_admin_email_is_refused(app, settings):
    create_admin(settings, "boss@example.com", "Boss", "admin-password-1")
    with pytest.raises(Conflict):
        create_admin(settings, "boss@example.com", "Boss Again", "admin-password-1")


@pytest.mark.parametrize(
    ("email", "name", "password"),
    [
        ("not-an-email", "N", "long-enough-pw"),
        ("a@example.com", " ", "long-enough-pw"),
        ("a@example.com", "N", "short"),
    ],
)
def test_script_validates_input(app, settings, email, name, password):
    with pytest.raises(ValueError):
        create_admin(settings, email, name, password)


def test_command_line_entry_point(app, settings, monkeypatch, capsys, db_rows):
    monkeypatch.setenv("LIBCHECK_DATABASE_URL", settings.database_url)
    monkeypatch.setenv("LIBCHECK_ADMIN_PASSWORD", "admin-password-1")
    from app.settings import get_settings

    get_settings.cache_clear()
    try:
        assert main(["--email", "cli@example.com", "--name", "Cli Admin"]) == 0
        assert main(["--email", "cli@example.com", "--name", "Cli Admin"]) == 1  # duplicate
    finally:
        get_settings.cache_clear()
    output = capsys.readouterr()
    assert "Created admin cli@example.com" in output.out
    assert "already exists" in output.err
    assert [u.role for u in db_rows(User)] == ["admin"]


def test_no_api_route_can_create_an_admin(client):
    """Registration refuses a role, and there is no other create-user route."""
    paths = client.get("/openapi.json").json()["paths"]
    creators = [(m, p) for p, ops in paths.items() for m in ops if m == "post" and "users" in p]
    assert creators == []
