import shutil
from itertools import count
from pathlib import Path
from types import SimpleNamespace

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.main import create_app
from app.models.audit import AuditLog
from app.models.user import User
from app.security import create_access_token, hash_password
from app.settings import Settings
from tests.helpers import TEST_PASSWORD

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
        sqlite_busy_timeout_ms=1000,  # short enough for lock tests, long enough for races
    )


@pytest.fixture(scope="session")
def migrated_template(tmp_path_factory) -> Path:
    """Run the real Alembic migrations ONCE; every test then starts from a copy of the file."""
    path = tmp_path_factory.mktemp("template") / "template.db"
    run_migrations(f"sqlite:///{path}")
    return path


@pytest.fixture
def app(settings, migrated_template):
    """A real app on a real SQLite file whose tables were built by the migrations."""
    shutil.copyfile(migrated_template, settings.database_url.removeprefix("sqlite:///"))
    application = create_app(settings)
    yield application
    application.state.db.dispose()


@pytest.fixture
def client(app):
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture(scope="session")
def password_hash() -> str:
    """Argon2 is deliberately slow, so hash the shared test password only once."""
    return hash_password(TEST_PASSWORD)


@pytest.fixture
def create_user(app, password_hash):
    """create_user(role="member") -> object with id, email, role, password. Inserted directly."""
    numbers = count(1)

    def make(role="member", email=None, name=None, is_active=True) -> SimpleNamespace:
        n = next(numbers)
        email = email or f"{role}{n}@example.com"
        with app.state.db.write_session() as db:
            user = User(
                email=email,
                name=name or f"Test {role.title()} {n}",
                password_hash=password_hash,
                role=role,
                is_active=is_active,
            )
            db.add(user)
            db.commit()
            return SimpleNamespace(
                id=user.id, email=email, role=role, name=user.name, password=TEST_PASSWORD
            )

    return make


@pytest.fixture
def headers_for(app, settings):
    """headers_for(user) -> Authorization header with a valid token for that user."""

    def make(user) -> dict:
        with app.state.db.read_session() as db:
            row = db.get(User, user.id)
            token = create_access_token(row, settings)
        return {"Authorization": f"Bearer {token}"}

    return make


@pytest.fixture
def member(create_user):
    return create_user("member")


@pytest.fixture
def librarian(create_user):
    return create_user("librarian")


@pytest.fixture
def admin(create_user):
    return create_user("admin")


@pytest.fixture
def db_rows(app):
    """db_rows(Model) -> all rows of a table, read straight from the database."""

    def read(model):
        with app.state.db.read_session() as db:
            return list(db.scalars(select(model).order_by(model.id)))

    return read


@pytest.fixture
def audit_rows(db_rows):
    def read(action=None):
        rows = db_rows(AuditLog)
        return [r for r in rows if action is None or r.action == action]

    return read


@pytest.fixture
def db(app):
    """A write session for tests that call services directly."""
    with app.state.db.write_session() as session:
        yield session
