"""Proves the SQLAlchemy event setup in app/db.py does what its docstring says."""

import pytest
from sqlalchemy import text
from sqlalchemy.exc import OperationalError


def pragma(db, name):
    return db.execute(text(f"PRAGMA {name}")).scalar()


def test_foreign_keys_are_on_for_every_new_connection(app):
    engine = app.state.db.engine
    # Hold several connections at once so the pool must open several NEW ones.
    connections = [engine.connect() for _ in range(3)]
    try:
        for connection in connections:
            assert connection.exec_driver_sql("PRAGMA foreign_keys").scalar() == 1
    finally:
        for connection in connections:
            connection.close()


def test_busy_timeout_and_wal_are_set(app, settings):
    with app.state.db.read_session() as db:
        assert pragma(db, "busy_timeout") == settings.sqlite_busy_timeout_ms
        assert pragma(db, "journal_mode") == "wal"


def test_write_session_blocks_a_second_writer(app):
    """BEGIN IMMEDIATE: the second writer cannot even START until the first finishes."""
    database = app.state.db
    first = database.write_session()
    first.execute(text("SELECT 1"))  # transaction begins here -> write lock taken
    second = database.write_session()
    try:
        with pytest.raises(OperationalError, match="locked"):
            second.execute(text("SELECT 1"))  # waits busy_timeout (300 ms), then fails
    finally:
        second.close()
        first.close()


def test_read_session_is_not_blocked_by_a_writer(app):
    database = app.state.db
    writer = database.write_session()
    writer.execute(text("SELECT 1"))  # writer holds the write lock
    try:
        with database.read_session() as reader:
            assert reader.execute(text("SELECT 1")).scalar() == 1
    finally:
        writer.close()


def test_two_readers_do_not_block_each_other(app):
    database = app.state.db
    with database.read_session() as a, database.read_session() as b:
        assert a.execute(text("SELECT 1")).scalar() == 1
        assert b.execute(text("SELECT 1")).scalar() == 1


def test_read_session_cannot_write(app):
    with app.state.db.read_session() as db:
        with pytest.raises(OperationalError, match="readonly"):
            db.execute(text("DELETE FROM users"))


def test_query_only_does_not_leak_through_the_connection_pool(app):
    """read -> write -> read on ONE pooled connection: write works, last read still can't."""
    database = app.state.db
    insert = text(
        "INSERT INTO users (email, name, password_hash, created_at) "
        "VALUES ('pool@example.test', 'P', 'x', '2026-01-01 00:00:00')"
    )

    with database.read_session() as db:
        first_connection = db.connection().connection.dbapi_connection
        assert pragma(db, "query_only") == 1

    with database.write_session() as db:
        # Same underlying sqlite connection, handed back out by the pool.
        assert db.connection().connection.dbapi_connection is first_connection
        assert pragma(db, "query_only") == 0
        db.execute(insert)
        db.commit()

    with database.read_session() as db:
        assert db.connection().connection.dbapi_connection is first_connection
        assert pragma(db, "query_only") == 1
        with pytest.raises(OperationalError, match="readonly"):
            db.execute(text("DELETE FROM users"))
        db.rollback()
        # and the data written in between is visible
        assert db.execute(text("SELECT COUNT(*) FROM users")).scalar() == 1


def test_write_session_commit_persists_and_rollback_undoes(app):
    database = app.state.db
    insert = text(
        "INSERT INTO users (email, name, password_hash, created_at) "
        "VALUES ('a@example.test', 'A', 'x', '2026-01-01 00:00:00')"
    )
    with database.write_session() as db:
        db.execute(insert)
        db.rollback()
    with database.read_session() as db:
        assert db.execute(text("SELECT COUNT(*) FROM users")).scalar() == 0

    with database.write_session() as db:
        db.execute(insert)
        db.commit()
    with database.read_session() as db:
        assert db.execute(text("SELECT COUNT(*) FROM users")).scalar() == 1


def test_database_rejects_a_row_pointing_nowhere(app):
    """Foreign keys really are enforced (checked later by real tables; here via PRAGMA check)."""
    with app.state.db.write_session() as db:
        db.execute(text("CREATE TABLE parent (id INTEGER PRIMARY KEY)"))
        db.execute(text("CREATE TABLE child (p INTEGER REFERENCES parent(id))"))
        with pytest.raises(Exception, match="FOREIGN KEY"):
            db.execute(text("INSERT INTO child (p) VALUES (999)"))
        db.rollback()
