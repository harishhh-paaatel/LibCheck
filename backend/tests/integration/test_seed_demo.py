import pytest

from app.cli import seed_demo
from app.models.audit import AuditLog
from app.models.fine import Fine
from app.models.loan import Loan
from app.settings import get_settings
from tests.helpers import TEST_PASSWORD


def test_seed_creates_demo_data_that_can_be_used(app, client, db_rows):
    summary = seed_demo.seed(app.state.settings, app.state.db, TEST_PASSWORD)
    assert summary == {"books": 10, "accounts": 5}
    assert len(db_rows(Fine)) == 2 and len(db_rows(Loan)) == 8
    assert len(db_rows(AuditLog)) > 40
    response = client.post(
        "/api/v1/auth/login", json={"email": "asha@example.com", "password": TEST_PASSWORD}
    )
    assert response.status_code == 200


def test_seed_refuses_a_database_that_has_books(app):
    seed_demo.seed(app.state.settings, app.state.db, TEST_PASSWORD)
    with pytest.raises(RuntimeError, match="already has books"):
        seed_demo.seed(app.state.settings, app.state.db, TEST_PASSWORD)


def test_seed_command_refuses_production(monkeypatch, capsys):
    monkeypatch.setenv("LIBCHECK_ENV", "production")
    monkeypatch.setenv("LIBCHECK_JWT_SECRET", "x" * 40)
    get_settings.cache_clear()
    try:
        assert seed_demo.main() == 1
    finally:
        get_settings.cache_clear()
    assert "production" in capsys.readouterr().err
