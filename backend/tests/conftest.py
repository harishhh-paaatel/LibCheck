from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient

from app.main import create_app
from app.settings import Settings

BACKEND_DIR = Path(__file__).resolve().parents[1]


def run_migrations(database_url: str) -> None:
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    config.attributes["database_url"] = database_url
    command.upgrade(config, "head")


@pytest.fixture
def settings(tmp_path) -> Settings:
    """Settings pointing at a brand-new temporary SQLite file."""
    return Settings(
        _env_file=None,  # ignore any developer .env
        env="test",
        database_url=f"sqlite:///{tmp_path / 'test.db'}",
        jwt_secret="test-secret-test-secret-test-secret-123",
        sqlite_busy_timeout_ms=300,  # short, so lock tests fail fast
    )


@pytest.fixture
def app(settings):
    """A real app on a real SQLite file whose tables were built by the migrations."""
    run_migrations(settings.database_url)
    application = create_app(settings)
    yield application
    application.state.db.dispose()


@pytest.fixture
def client(app):
    with TestClient(app) as test_client:
        yield test_client
