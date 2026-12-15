import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError

from app.models import Base


def test_migration_creates_users_table(app):
    with app.state.db.read_session() as db:
        tables = set(inspect(db.connection()).get_table_names())
    assert {"users", "alembic_version"} <= tables


def test_models_and_migrations_agree(app):
    """If someone edits a model but forgets the migration, this fails."""
    with app.state.db.engine.connect() as connection:
        context = MigrationContext.configure(
            connection,
            opts={
                "compare_type": True,
                "include_object": lambda obj, name, type_, reflected, compare_to: (
                    not name.startswith("books_fts")
                ),
            },
        )
        assert compare_metadata(context, Base.metadata) == []


def test_users_table_enforces_valid_roles(app):
    with app.state.db.write_session() as db:
        with pytest.raises(IntegrityError, match="role_valid"):
            db.execute(
                text(
                    "INSERT INTO users (email, name, password_hash, role, created_at) "
                    "VALUES ('b@example.test', 'B', 'x', 'superuser', '2026-01-01')"
                )
            )
        db.rollback()
