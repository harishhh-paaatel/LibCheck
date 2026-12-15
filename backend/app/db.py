"""Database connection: how LibCheck makes SQLite behave like a real transactional database.

The problem
-----------
Python's sqlite3 driver is "lazy" about transactions. It only starts one when it sees an
INSERT/UPDATE/DELETE, and it starts a *deferred* one (BEGIN). A deferred transaction takes
the write lock late. Two requests can both read "1 copy available", then both try to write,
and one of them fails halfway (or worse, both think they won).

The fix (three steps, all done with SQLAlchemy events below)
------------------------------------------------------------
1. "connect" event: switch the driver to isolation_level=None. Now the driver never
   starts or ends transactions by itself. SQLAlchemy is in charge. We also turn on
   foreign keys (SQLite has them OFF by default, per connection!), set a busy timeout
   and WAL mode.
2. "begin" event: SQLAlchemy fires this whenever a transaction starts. We send the BEGIN
   ourselves:
      * write sessions  -> BEGIN IMMEDIATE : take the write lock NOW. A second writer waits
        (up to the busy timeout) until the first commits. So "check availability, then
        borrow" can never interleave between two requests.
      * read sessions   -> plain BEGIN : takes no write lock, so searches never block each
        other, and (in WAL mode) never wait behind a writer.
3. Read sessions also set PRAGMA query_only=ON, so a read-only request that tries to write
   fails loudly instead of quietly grabbing the write lock.

A session is a "write" session when its engine carries the execution option
libcheck_write=True (see Database.write_session).
"""

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker

WRITE_OPTION = "libcheck_write"


def make_engine(database_url: str, busy_timeout_ms: int) -> Engine:
    engine = create_engine(
        database_url,
        # FastAPI runs sync endpoints in a thread pool, so a pooled connection may be
        # used by different threads (never by two at once).
        connect_args={"check_same_thread": False, "timeout": busy_timeout_ms / 1000},
    )

    @event.listens_for(engine, "connect")
    def on_connect(dbapi_connection, connection_record):
        dbapi_connection.isolation_level = None  # step 1: driver stops managing transactions
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys = ON")
        cursor.execute(f"PRAGMA busy_timeout = {int(busy_timeout_ms)}")
        cursor.execute("PRAGMA journal_mode = WAL")  # readers do not block the writer
        cursor.close()

    @event.listens_for(engine, "begin")
    def on_begin(connection):
        if connection.get_execution_options().get(WRITE_OPTION):
            connection.exec_driver_sql("PRAGMA query_only = OFF")
            connection.exec_driver_sql("BEGIN IMMEDIATE")  # step 2: take the write lock now
        else:
            connection.exec_driver_sql("PRAGMA query_only = ON")  # step 3
            connection.exec_driver_sql("BEGIN")

    return engine


class Database:
    """Owns the engine and hands out read or write sessions."""

    def __init__(self, database_url: str, busy_timeout_ms: int):
        self.engine = make_engine(database_url, busy_timeout_ms)
        # expire_on_commit=False: objects stay readable after commit (no surprise reloads).
        self._read = sessionmaker(bind=self.engine, expire_on_commit=False)
        self._write = sessionmaker(
            bind=self.engine.execution_options(**{WRITE_OPTION: True}),
            expire_on_commit=False,
        )

    def read_session(self) -> Session:
        return self._read()

    def write_session(self) -> Session:
        return self._write()

    def dispose(self) -> None:
        self.engine.dispose()
