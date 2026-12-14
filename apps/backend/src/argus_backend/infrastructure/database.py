"""Backend-owned SQLite engine, declarative base and bounded units of work.

One backend process owns central writes. UAV runtimes never open this database.
"""

import re
import threading
from collections import deque
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import Depends, Request
from sqlalchemy import DateTime, Engine, MetaData, create_engine, event, text
from sqlalchemy.engine.interfaces import Dialect
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.types import TypeDecorator

NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


class UtcDateTime(TypeDecorator[datetime]):
    """Stores aware datetimes as UTC and returns them timezone-aware.

    SQLite has no timezone-aware type, so naive input is rejected rather than guessed.
    """

    impl = DateTime
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("naive datetimes cannot be persisted")
        return value.astimezone(UTC).replace(tzinfo=None)

    def process_result_value(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        return None if value is None else value.replace(tzinfo=UTC)


def _configure_sqlite(dbapi_connection: Any, _record: Any) -> None:
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.execute("PRAGMA journal_mode=WAL")
    cursor.execute("PRAGMA synchronous=FULL")
    cursor.execute("PRAGMA busy_timeout=5000")
    cursor.close()


def make_engine(url: str) -> Engine:
    engine = create_engine(url)
    if engine.dialect.name == "sqlite":
        event.listen(engine, "connect", _configure_sqlite)
    return engine


WRITE_WAIT_S = 30.0
"""How long a writer waits for its turn before the request fails."""

# pysqlite opens its transaction at the first of these (and the write lock with it).
_WRITE = re.compile(r"\s*(INSERT|UPDATE|DELETE|REPLACE)\b", re.IGNORECASE)
_HAS_TURN = "argus_has_write_turn"


class WriteQueue:
    """This process's write transactions, one at a time, in the order they asked (#175).

    SQLite's busy handler is no queue: a waiting writer sleeps and retries (every 100 ms
    after the first few tries), so a writer that starts its next transaction right after its
    commit, as live sync does, takes the lock again before the sleepers wake, and they fail
    with "database is locked" when ``busy_timeout`` runs out. Here each waiter is handed the
    turn in order. SQLite's own lock and busy timeout still order this process against others
    (``argus-admin``).
    """

    def __init__(self, wait_s: float = WRITE_WAIT_S) -> None:
        self._wait_s = wait_s
        self._mutex = threading.Lock()
        self._busy = False
        self._waiting: deque[threading.Event] = deque()

    def acquire(self) -> None:
        with self._mutex:
            if not self._busy:
                self._busy = True
                return
            turn = threading.Event()
            self._waiting.append(turn)
        if turn.wait(self._wait_s):
            return
        with self._mutex:
            if turn.is_set():  # handed over just as the wait ran out
                return
            self._waiting.remove(turn)
        raise TimeoutError(f"no turn to write to the database within {self._wait_s:g} s")

    def release(self) -> None:
        with self._mutex:
            if self._waiting:
                self._waiting.popleft().set()  # handed over: still busy
            else:
                self._busy = False


class Database:
    """Owns the engine and session factory for one backend process."""

    def __init__(self, url: str) -> None:
        self.engine = make_engine(url)
        self._sessions = sessionmaker(self.engine, expire_on_commit=False)
        self.writes = WriteQueue()
        if self.engine.dialect.name == "sqlite":
            event.listen(self.engine, "before_cursor_execute", self._before_execute)
            event.listen(self.engine, "checkin", self._checkin)

    def _before_execute(self, connection: Any, _cursor, statement: str, *_args: Any) -> None:
        """A transaction's first write waits for its turn, which it keeps until the connection
        returns to the pool (after its commit or rollback)."""

        if connection.info.get(_HAS_TURN) or not _WRITE.match(statement):
            return
        self.writes.acquire()
        connection.info[_HAS_TURN] = True

    def _checkin(self, _dbapi_connection: Any, record: Any) -> None:
        if record.info.pop(_HAS_TURN, False):
            self.writes.release()

    @contextmanager
    def unit_of_work(self) -> Iterator[Session]:
        """One bounded transaction: commits on success, rolls back on any exception."""

        with self._sessions.begin() as session:
            yield session

    def dispose(self) -> None:
        self.engine.dispose()


def lock_for_write(session: Session) -> None:
    """Take the database write lock now, like ``BEGIN IMMEDIATE``.

    Call it first in a unit of work that checks something and then writes based on it:
    a concurrent writer then waits (its turn in :class:`WriteQueue`, then the busy timeout)
    and sees this one's committed result, instead of passing the same check. The no-op UPDATE
    opens SQLite's write transaction.
    """

    session.execute(text("UPDATE alembic_version SET version_num = version_num WHERE 0"))


def read_snapshot(session: Session) -> None:
    """Read everything this unit of work reads from one snapshot of the database.

    pysqlite opens a transaction only at the first write, so each query of a unit that never
    writes sees the latest commit: a view built from two queries could pair rows of two
    commits (a sighting without its estimate under live sync, #175). For units that only read.
    """

    if session.get_bind().dialect.name == "sqlite":
        session.connection().exec_driver_sql("BEGIN")


def request_session(request: Request) -> Iterator[Session]:
    """FastAPI dependency: one unit of work per request (commit on success, else rollback)."""

    with request.app.state.database.unit_of_work() as session:
        yield session


def request_read_session(request: Request) -> Iterator[Session]:
    """FastAPI dependency: one read-only unit of work per request, on one snapshot."""

    with request.app.state.database.unit_of_work() as session:
        read_snapshot(session)
        yield session


# scope="function": commit before the response is sent. With FastAPI's default request scope
# the transaction would commit only after the client already received its success response.
DbSession = Annotated[Session, Depends(request_session, scope="function")]
ReadSession = Annotated[Session, Depends(request_read_session, scope="function")]
