"""Alembic environment. Run migrations with:  alembic upgrade head

Tables are created and changed ONLY through migrations (never Base.metadata.create_all).
"""

from logging.config import fileConfig

from alembic import context

from app.db import WRITE_OPTION, make_engine
from app.models import Base
from app.settings import get_settings

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = Base.metadata


def include_object(obj, name, type_, reflected, compare_to):
    """The FTS5 virtual table (and its shadow tables) are managed by hand in a migration,
    so autogenerate must not try to drop them."""
    return not (type_ == "table" and name.startswith("books_fts"))


def run_migrations_online() -> None:
    settings = get_settings()
    # Tests pass a temporary database through config.attributes; the CLI uses settings.
    url = config.attributes.get("database_url") or settings.database_url
    # Same engine setup as the app (foreign keys on, BEGIN IMMEDIATE for writes).
    engine = make_engine(url, settings.sqlite_busy_timeout_ms).execution_options(
        **{WRITE_OPTION: True}
    )
    with engine.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            render_as_batch=True,  # lets later migrations alter SQLite tables safely
            compare_type=True,
            include_object=include_object,
        )
        with context.begin_transaction():
            context.run_migrations()
        connection.commit()
    engine.dispose()


run_migrations_online()
